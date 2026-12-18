"""Strict validation of the /ask question (owner ruling), checked before anything else reads it.

A question may hold only letters a-z A-Z, digits 0-9, spaces and ? . , - ' ( ) / % ₹ : ; = and at most MAX_CHARS
characters. Anything outside the allowlist is refused: JSON, HTML tags, markdown code and fences, brackets,
backslash, pipe, $, quotes and control characters (newlines and tabs included). The refusal never repeats the
rejected text. An empty question is not judged here; answer.py keeps its own reply for it.
"""
import re

MAX_CHARS = 300
ALLOWED = re.compile(r"[A-Za-z0-9 ?.,\-'()/%₹:;=]*")
MESSAGES = {
    "characters": "Your question contains characters that are not allowed. Please use only letters, numbers,"
                  " spaces and these characters: ? . , - ' ( ) / % ₹ : ; =",
    "length": f"Your question is too long. Please keep it to {MAX_CHARS} characters or fewer.",
}


def problem(question: str) -> str | None:
    """None when the question may be answered, else a MESSAGES key."""
    if len(question) > MAX_CHARS:
        return "length"
    if not ALLOWED.fullmatch(question):
        return "characters"
    return None
