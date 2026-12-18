"""Conversation memory: which claim or policy a person was just asking about, so a follow-up that names none
("And how much will it pay once it is approved?") can be answered about it. The idea is the Ashadeepa fork's
app/memory.py; the access rules are ours.

- Keyed by (role, user id, conversation_id). Another user, or the same id under another role, who sends the same
  conversation_id starts empty, so one person's claim never becomes another person's context. A question with no
  conversation_id or no user id is never remembered.
- Identifiers only: one claim number, one policy number and the intent label of the last question. Never the
  question text, an answer, a contact detail or document text. remember() refuses anything else.
- Not a permission: answer.respond runs the guard first, then passes a carried number through the same access
  check as a named one (answer._scope), on every use. A number that fails the check is forgotten.
- Bounded: at most max_entries conversations (least recently used dropped first), each forgotten ttl seconds after
  its last use.
- In-process, so the Cloud Run service runs one instance (--max-instances 1, owner ruling 8).
"""
import re
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass

MAX_ENTRIES = 5000  # conversations kept
TTL_SECONDS = 2 * 3600  # a conversation silent this long is forgotten

CLAIM = re.compile(r"CL-\d{2}-\d{7}")
POLICY = re.compile(r"LS-PC-\d{2}-\d{6}")
INTENT = re.compile(r"[a-z_]{1,40}")


@dataclass(frozen=True)
class Entry:
    claim: str | None = None
    policy: str | None = None
    intent: str | None = None  # the handler intent label of the last question, never its text
    at: float = 0.0  # when the entry was last used (the memory's clock)


def _checked(value: str | None, pattern: re.Pattern, what: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise ValueError(f"memory holds only a {what}")
    return value


class Memory:
    def __init__(self, max_entries: int = MAX_ENTRIES, ttl: float = TTL_SECONDS,
                 clock: Callable[[], float] = time.monotonic):
        self.max_entries, self.ttl, self._clock = max_entries, ttl, clock
        self._entries: OrderedDict[tuple, Entry] = OrderedDict()
        self._lock = threading.Lock()

    @staticmethod
    def key(user: dict, conversation_id: str | None) -> tuple | None:
        if not conversation_id or not user.get("id"):
            return None
        return (str(user.get("role") or ""), str(user["id"]), str(conversation_id))

    def __len__(self) -> int:
        with self._lock:
            self._expire(self._clock())
            return len(self._entries)

    def recall(self, user: dict, conversation_id: str | None) -> Entry | None:
        """This person's entry for this conversation, or None. A stale entry is dropped, not returned."""
        key = self.key(user, conversation_id)
        if key is None:
            return None
        with self._lock:
            now = self._clock()
            self._expire(now)
            entry = self._entries.get(key)
            if entry is None:
                return None
            self._entries[key] = entry = Entry(entry.claim, entry.policy, entry.intent, now)
            self._entries.move_to_end(key)
            return entry

    def remember(self, user: dict, conversation_id: str | None, *, claim: str | None = None,
                 policy: str | None = None, intent: str | None = None) -> None:
        """Replace this person's entry for this conversation. Raises ValueError for anything but identifiers."""
        entry = Entry(_checked(claim, CLAIM, "claim number"), _checked(policy, POLICY, "policy number"),
                      _checked(intent, INTENT, "intent label"))
        key = self.key(user, conversation_id)
        if key is None:
            return
        with self._lock:
            now = self._clock()
            self._expire(now)
            self._entries[key] = Entry(entry.claim, entry.policy, entry.intent, now)
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)

    def forget(self, user: dict, conversation_id: str | None) -> None:
        key = self.key(user, conversation_id)
        if key is not None:
            with self._lock:
                self._entries.pop(key, None)

    def _expire(self, now: float) -> None:
        """Drop entries past their time-to-live. Oldest use first, so the scan stops at the first fresh one."""
        while self._entries:
            key, entry = next(iter(self._entries.items()))
            if now - entry.at <= self.ttl:
                break
            del self._entries[key]
