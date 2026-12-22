"""LangSmith tracing for the /ask pipeline. Off unless LANGSMITH_TRACING=true and LANGSMITH_API_KEY are set.

Each /ask becomes one trace: ask > extract, judge, retrieve, h_<intent>, generate.

What leaves the service:
  default            metadata only: role, intent, path, decline scores, Jev probabilities, source file names,
                     retrieved chunk ids and scores, counts and timings. No question, answer or clause text.
  LANGSMITH_LOG_TEXT=true
                     also the question and answer, after masking Aadhaar, phone, email and PAN for every role.
                     SIU and fraud answers are never sent as text.

Tracing must never change an answer or fail a request: every hook here swallows its own errors, and with
tracing off `traced` returns the function unchanged.
"""
from __future__ import annotations

import os
import re

ENABLED = os.environ.get("LANGSMITH_TRACING", "").strip().lower() == "true" and bool(os.environ.get("LANGSMITH_API_KEY"))
LOG_TEXT = os.environ.get("LANGSMITH_LOG_TEXT", "").strip().lower() == "true"
SECRET_INTENTS = {"siu_finding", "fraud_flag"}

_client = None
if ENABLED:
    try:
        from langsmith import Client, traceable as _traceable
        _client = Client()
    except Exception as e:  # SDK missing or misconfigured: run untraced
        print(f"WARNING LangSmith tracing off: {type(e).__name__}: {e}")
        ENABLED = False

AADHAAR = re.compile(r"\b\d{4}\s?\d{4}\s?(\d{4})\b")
PHONE = re.compile(r"(?:\+?91[\s-]?)?\b[6-9]\d{4}[\s-]?\d{5}\b")
EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")


def scrub(s):
    """Mask personal data the way the most restricted role sees it (manual 9.2, 9.4), plus PAN."""
    if not isinstance(s, str):
        return s
    s = AADHAAR.sub(lambda m: "XXXX XXXX " + m.group(1), s)
    s = PHONE.sub(lambda m: "•••••" + re.sub(r"\D", "", m.group(0))[-4:], s)
    s = EMAIL.sub("•••@•••", s)
    return PAN.sub("XXXXX####X", s)


def _safe(fn):
    def run(x):
        try:
            return fn(x)
        except Exception as e:
            return {"trace_error": type(e).__name__}
    return run


def traced(name: str, run_type: str = "chain", inputs=None, outputs=None):
    """Decorator. `inputs` gets the call's arguments as a dict, `outputs` the return value; each returns
    the dict that is sent. Leaving one out sends nothing for that side."""
    def wrap(fn):
        if not ENABLED:
            return fn
        return _traceable(name=name, run_type=run_type, client=_client,
                          process_inputs=_safe(inputs or (lambda a: {})),
                          process_outputs=_safe(outputs or (lambda r: {})))(fn)
    return wrap


# ------------------------------------------------ what each step sends

def _output(r):
    return r.get("output") if isinstance(r, dict) and set(r) == {"output"} else r


def ask_in(a):
    user = a.get("user") or {}
    out = {"role_claimed": user.get("role"), "conversation": bool(a.get("conversation_id")),
           "question_chars": len(a.get("question") or "")}
    if LOG_TEXT:
        out["question"] = scrub(a.get("question"))
    return out


def ask_out(r):
    r = _output(r)
    dbg = r.get("debug", {})
    out = {"path": r.get("_path"), "refused": r.get("refused"), "intent": dbg.get("intent"),
           "role_used": dbg.get("role_used"), "judged_by": dbg.get("judged_by"), "intent_prob": dbg.get("intent_prob"),
           "carried": dbg.get("carried"), "declines": dbg.get("declines"), "sources": r.get("sources"),
           "has_value": r.get("value") is not None}
    secret = dbg.get("intent") in SECRET_INTENTS or any("SIU" in str(s) for s in r.get("sources") or [])
    if LOG_TEXT and not secret:
        out["answer"] = scrub(r.get("answer"))
        out["value"] = scrub(r.get("value"))
    return out


def extract_out(r):
    return {k: len(v) for k, v in _output(r).items()}


def judge_in(a):
    return {"role": a.get("role")}


def judge_out(r):
    r = _output(r)
    return {"intent": r.get("intent"), "by": r.get("by"), "intent_prob": r.get("intent_prob"), "declines": r.get("declines")}


def retrieve_in(a):
    return {"version": a.get("version"), "k": a.get("k"), "include_status": a.get("include_status"),
            "allow_records": a.get("allow_records")}


def retrieve_out(r):
    return {"chunks": [{"file": c.get("file"), "locator": c.get("locator"), "bm25": round(c.get("score", 0), 3),
                        "dense": c.get("dense")} for c in _output(r)]}


def handler_out(r):
    r = _output(r)
    return {"refused": r.get("refused"), "sources": r.get("sources"), "llm": bool(r.get("_gen"))}


def generate_in(a):
    return {"passages": [{"id": p.get("id"), "file": p.get("file"), "locator": p.get("locator")} for p in a.get("passages") or []],
            "expected_value": a.get("expected_value") is not None, "max_chars": a.get("max_chars")}


def generate_out(r):
    r = _output(r)
    if not r:
        return {"answered": False}
    out = {"answered": True, "chars": len(r.get("text") or ""), "cited": r.get("cited")}
    if LOG_TEXT:
        out["text"] = scrub(r.get("text"))
    return out
