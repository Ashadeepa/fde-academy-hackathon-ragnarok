"""Conversation memory: what a follow-up question leaves out, taken from the same person's earlier turns.

- Scoped to (role, user id, conversation_id): another user who sends the same conversation_id starts empty,
  so one person's claim never becomes another person's context.
- Bounded: conversations expire after MEMORY_TTL_SECONDS of silence, and at most MEMORY_MAX_CONVERSATIONS
  are kept (least recently used dropped first).
- Carries slots (claim, policy, garage, city, part/material) and the last intent. A carried claim still goes
  through the access check like any other, so memory never widens what someone may see.
- Storage: Upstash Redis (REST API) when UPSTASH_REDIS_REST_URL and UPSTASH_REDIS_REST_TOKEN are set, so a conversation
  survives restarts and any Cloud Run instance can serve any turn. Without them, or while Redis is unreachable, an
  in-process store is used (then keep one instance). Keys are namespaced by MEMORY_PREFIX and expire with the TTL.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from collections import OrderedDict

import httpx

SLOTS = ("claims", "policies", "garages", "cities")
FOLLOWUP = re.compile(
    r"^\s*(?:and|also|then|so|but|ok(?:ay)?|what about|how about|same for|and for|and what|and how|and who|and is|and does|and on|and if)\b"
    r"|\b(?:it|its|it's|this|that|these|those|same|the claim|the policy|the garage|this one|that one|him|her|his|their|them)\b",
    re.I)


class Redis:
    """The few Redis commands memory needs, over Upstash's REST API. One persistent connection, short timeouts."""

    def __init__(self, url: str, token: str, transport=None):
        self.url = url.rstrip("/")
        self.http = httpx.Client(timeout=float(os.environ.get("REDIS_TIMEOUT", 2.5)), transport=transport,
                                 headers={"Authorization": f"Bearer {token}"}, limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=300))

    def cmd(self, *args):
        r = self.http.post(self.url, json=list(args))
        r.raise_for_status()
        j = r.json()
        if "error" in j:
            raise RuntimeError(j["error"])
        return j.get("result")


class ConversationMemory:
    def __init__(self, ttl: int | None = None, max_conversations: int | None = None, redis: Redis | None = None):
        self.ttl = ttl or int(os.environ.get("MEMORY_TTL_SECONDS", 2 * 3600))
        self.max = max_conversations or int(os.environ.get("MEMORY_MAX_CONVERSATIONS", 5000))
        self._store: OrderedDict[tuple, dict] = OrderedDict()
        self._lock = threading.Lock()
        self.prefix = os.environ.get("MEMORY_PREFIX", "lanesure:mem:")
        self.redis = redis
        self.error = None
        self._down_until = 0.0
        if self.redis is None and os.environ.get("UPSTASH_REDIS_REST_URL") and os.environ.get("UPSTASH_REDIS_REST_TOKEN"):
            self.redis = Redis(os.environ["UPSTASH_REDIS_REST_URL"], os.environ["UPSTASH_REDIS_REST_TOKEN"])

    def status(self) -> dict:
        return {"backend": "upstash-redis" if self.redis and time.time() >= self._down_until else "in-process",
                "configured": self.redis is not None, "last_error": self.error}

    def _rkey(self, k: tuple) -> str:
        return self.prefix + ":".join(k)

    def _redis_ok(self) -> bool:
        return self.redis is not None and time.time() >= self._down_until

    def _redis_failed(self, e: Exception):
        self.error = f"{type(e).__name__}: {str(e)[:120]}"
        self._down_until = time.time() + 30  # fall back to the local store for 30 s, then try again
        print(f"memory: redis unavailable ({self.error}); using in-process store")

    @staticmethod
    def key(user: dict, conversation_id: str | None):
        if not conversation_id:
            return None
        return (user.get("role", ""), user.get("id", ""), str(conversation_id))

    def get(self, user: dict, conversation_id: str | None) -> dict:
        k = self.key(user, conversation_id)
        if k is None:
            return {}
        if self._redis_ok():
            try:
                raw = self.redis.cmd("GET", self._rkey(k))
                mem = json.loads(raw) if raw else {"turns": []}
                mem["_k"], mem["_t"] = k, time.time()
                self.error = None
                return mem
            except Exception as e:
                self._redis_failed(e)
        with self._lock:
            now = time.time()
            for old in [x for x, v in self._store.items() if now - v["_t"] > self.ttl]:
                del self._store[old]
            mem = self._store.get(k)
            if mem is None:
                mem = {"_t": now, "_k": k, "turns": []}
                self._store[k] = mem
                while len(self._store) > self.max:
                    self._store.popitem(last=False)
            self._store.move_to_end(k)
            return mem

    @staticmethod
    def is_followup(q: str, ents: dict, mem: dict, has_own_topic: bool) -> bool:
        if not mem.get("turns"):
            return False
        if FOLLOWUP.search(q):
            return True
        # a short question with no topic and no IDs of its own ("And the approver?", "Today?") continues the thread
        return len(q.split()) <= 8 and not has_own_topic and not any(ents.get(s) for s in SLOTS)

    @staticmethod
    def fill(ents: dict, mem: dict) -> list[str]:
        """Fill each slot the follow-up leaves out. Returns the slots that were carried, for the debug trace."""
        carried = []
        for s in SLOTS:
            if not ents.get(s) and mem.get(s):
                ents[s] = list(mem[s])
                carried.append(s)
        for s in ("material", "part"):
            if not ents.get(s) and mem.get(s):
                ents[s] = mem[s]
                carried.append(s)
        return carried

    def remember(self, mem: dict, q: str, intent: str, ents: dict, res: dict):
        if mem is None or "_t" not in mem:
            return
        for s in SLOTS:
            if ents.get(s):
                mem[s] = list(ents[s][:1])
        for s in ("material", "part"):
            if ents.get(s):
                mem[s] = ents[s]
        mem["intent"] = intent
        mem["last_question"] = q
        mem["turns"] = (mem["turns"] + [{"q": q, "intent": intent, "value": res.get("value"), "refused": res.get("refused")}])[-6:]
        mem["_t"] = time.time()
        if self._redis_ok() and mem.get("_k"):
            try:
                body = {k: v for k, v in mem.items() if k not in ("_t", "_k")}
                self.redis.cmd("SET", self._rkey(mem["_k"]), json.dumps(body, ensure_ascii=False), "EX", str(self.ttl))
            except Exception as e:
                self._redis_failed(e)
