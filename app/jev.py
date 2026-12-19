"""TypeSafe Jev: the System One model that makes the assistant's judgments.

Jev answers typed questions about a state with probabilities, never with generated text:
  Choice -> one option from a set, with a probability for each option
  Noul   -> the probability that a yes/no question is true
Code decides what to do with those probabilities (thresholds live in assistant.py).

Without TYPESAFE_API_KEY, or when the API fails, ask() returns None and the caller uses its
keyword fallback, so the service keeps answering. Identical requests are cached, so the same
question gets the same judgment.
"""
from __future__ import annotations

import hashlib
import json
import os
import time

import httpx

API = os.environ.get("TYPESAFE_API_URL", "https://api.typesafe.ai/v1/systemone")
_cache: "OrderedDict[str, dict]" = __import__("collections").OrderedDict()  # bounded LRU: at most 500 judgments
_CACHE_MAX = 500
# One persistent connection. Opening a new connection to the API costs 25-75 s; a reused one answers in about 0.5 s.
_client: httpx.Client | None = None
_client_lock = __import__("threading").Lock()


def client() -> httpx.Client:
    global _client
    with _client_lock:
        if _client is None:
            _client = httpx.Client(timeout=None, limits=httpx.Limits(max_keepalive_connections=4, keepalive_expiry=600),
                                   headers={"Authorization": f"Bearer {os.environ.get('TYPESAFE_API_KEY', '')}",
                                            "Content-Type": "application/json"})
        return _client


def _ping():
    body = {"model": os.environ.get("JEV_MODEL", "jev-latest"), "state": "ping",
            "questions": {"ok": {"type": "noul", "instructions": "Is this a ping?"}}}
    try:
        client().post(API, json=body, timeout=120)
        return True
    except Exception as e:
        print(f"jev warm-up: {type(e).__name__}")
        return False


def start_keepalive(every: int = 60):
    """Warm the connection at startup (in the background), then keep it warm with a tiny request every minute."""
    if not enabled():
        return
    import threading

    def loop():
        t = time.time()
        ok = _ping()
        print(f"jev: connection {'warm' if ok else 'not ready'} after {time.time() - t:.1f}s")
        while True:
            time.sleep(every)
            _ping()
    threading.Thread(target=loop, daemon=True).start()
_last_error = {"error": None, "at": 0.0}


def enabled() -> bool:
    return bool(os.environ.get("TYPESAFE_API_KEY"))


def choice(instructions, options: dict[str, str]) -> dict:
    return {"type": "choice", "instructions": instructions, "criteria": options}


def noul(instructions, true: str | None = None, false: str | None = None) -> dict:
    q = {"type": "noul", "instructions": instructions}
    if true and false:
        q["criteria"] = {"true": true, "false": false}
    return q


def ask(state, questions: dict[str, dict], timeout: float | None = None) -> dict | None:
    """One System One request. Returns {question_id: answer} or None (no key, or the API failed)."""
    if not enabled() or not questions:
        return None
    # /ask must answer within 60 s; a slow Jev costs at most this long before the deterministic fallback answers
    timeout = timeout or float(os.environ.get("JEV_TIMEOUT", 20))
    body = {"model": os.environ.get("JEV_MODEL", "jev-latest"), "state": state, "questions": questions}
    key = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()
    if key in _cache:
        _cache.move_to_end(key)
        return _cache[key]
    # after a failure, skip Jev for a minute so a down API costs one timeout, not one per question
    if _last_error["error"] and time.time() - _last_error["at"] < 60:
        return None
    try:
        r = client().post(API, json=body, timeout=timeout)
        r.raise_for_status()
        answers = r.json().get("answers", {})
        _cache[key] = answers
        while len(_cache) > _CACHE_MAX:
            _cache.popitem(last=False)
        _last_error["error"] = None
        return answers
    except Exception as e:
        _last_error.update(error=f"{type(e).__name__}: {str(e)[:200]}", at=time.time())
        print(f"jev: {_last_error['error']}")
        return None


def status() -> dict:
    return {"enabled": enabled(), "model": os.environ.get("JEV_MODEL", "jev-latest"), "last_error": _last_error["error"]}


def p(answers: dict | None, qid: str) -> float | None:
    """Noul probability of yes, or None when Jev did not answer."""
    if not answers or qid not in answers:
        return None
    return answers[qid].get("noul")


def pick(answers: dict | None, qid: str) -> tuple[str | None, float]:
    """Choice answer and its probability."""
    if not answers or qid not in answers:
        return None, 0.0
    a = answers[qid]
    c = a.get("choice")
    return c, float((a.get("probabilities") or {}).get(c, a.get("confidence", 0.0)) or 0.0)
