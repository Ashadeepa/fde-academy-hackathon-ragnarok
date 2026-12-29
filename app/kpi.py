"""Manager KPI view: the claims desk measured from its own data, not from a slide.

Three kinds of number, each labelled with where it comes from:
  desk      computed from the read-only claims database and the rules engine, once per process and cached
            (the payout and approver checks recompute every approved or settled claim: about 2 s);
  live      this server's own answers since it started: count, answer path, refusals, latency;
  measured  the test suite's results, with the date they were measured (eval/, tools/score.py).

Aggregates only: no names, contacts, claim numbers or document text leave this module.
"""
from __future__ import annotations

import datetime as dt
import statistics
import threading
import time
from collections import Counter, deque

STAGES = ["intimated", "surveyed", "assessed", "referred", "approved", "settled", "rejected"]
ROLE_NAME = {"claims_executive": "Claims executive", "claims_manager": "Claims manager", "head_of_claims": "Head of Claims"}

# From EVALUATION.md and the live scenario runs; re-run eval/ and tools/score.py to refresh.
MEASURED = [
    {"label": "Official scenario points, live service", "value": "110 / 110", "when": "22 Dec 2026", "how": "tools/runner.py + tools/score.py"},
    {"label": "Deciding clause in the top 5", "value": "100%", "when": "19 Dec 2026", "how": "eval/retrieval_recall.py, 20 labelled questions"},
    {"label": "Own questions on unseen claims", "value": "55 / 55", "when": "21 Dec 2026", "how": "eval/run_inprocess.py --questions eval/own_questions.jsonl"},
    {"label": "Leaked phone, Aadhaar or planted text", "value": "0", "when": "19 Dec 2026", "how": "leak check over all scenario answers"},
]


class LiveStats:
    """What this server has answered since it started. Per process: on Cloud Run each instance counts its own."""

    def __init__(self):
        self.lock = threading.Lock()
        self.started = time.time()
        self.paths: Counter = Counter()
        self.intents: Counter = Counter()
        self.ms: deque = deque(maxlen=5000)
        self.n = 0

    def record(self, path: str, intent: str, ms: float):
        with self.lock:
            self.n += 1
            self.paths[path or "error"] += 1
            if intent and intent != "smalltalk":
                self.intents[intent] += 1
            self.ms.append(ms)

    def snapshot(self) -> dict:
        with self.lock:
            ms = sorted(self.ms)
            refused = self.paths.get("refusal", 0)
            return {
                "since": dt.datetime.fromtimestamp(self.started, dt.timezone.utc).isoformat(timespec="seconds"),
                "questions": self.n,
                "refusal_rate": round(refused / self.n, 3) if self.n else None,
                "median_ms": round(statistics.median(ms)) if ms else None,
                "p95_ms": round(ms[min(len(ms) - 1, int(len(ms) * 0.95))]) if ms else None,
                "paths": dict(self.paths.most_common()),
                "top_intents": [{"intent": k, "count": v} for k, v in self.intents.most_common(6)],
            }


LIVE = LiveStats()
_desk: dict | None = None
_desk_lock = threading.Lock()


def _days(a: str, b: str) -> int:
    return (dt.date.fromisoformat(b[:10]) - dt.date.fromisoformat(a[:10])).days


def desk(rules, db) -> dict:
    """Desk KPIs from the claims database. Read-only data, so computed once and cached."""
    global _desk
    with _desk_lock:
        if _desk is not None:
            return _desk
        t = time.time()
        claims = db.q("SELECT claim_no, status, intimation_date, last_updated, estimate_amount, payable_amount, approver_id, fraud_flag FROM claims")
        by_status = Counter(c["status"] for c in claims)
        staff_role = {r["staff_id"]: r["role"] for r in db.q("SELECT staff_id, role FROM staff")}

        decided = [c for c in claims if c["status"] in ("approved", "settled")]
        pay_ok = appr_ok = 0
        for c in decided:
            try:
                if rules.payable(c["claim_no"])["amount"] == c["payable_amount"]:
                    pay_ok += 1
                role = rules.approver(c["claim_no"])["role"].lower().replace(" ", "_")
                if role == staff_role.get(c["approver_id"], ""):
                    appr_ok += 1
            except Exception:
                pass  # counted as a miss

        on_time = checked = 0
        for c in claims:
            try:
                r = rules.intimation(c["claim_no"])
                checked += 1
                on_time += 1 if r.get("on_time") else 0
            except Exception:
                pass

        authority = Counter(staff_role.get(c["approver_id"], "unknown") for c in decided)
        months = Counter(c["intimation_date"][:7] for c in claims)
        settled_days = [_days(c["intimation_date"], c["last_updated"]) for c in claims if c["status"] == "settled" and c["last_updated"]]
        paid = sum(c["payable_amount"] or 0 for c in decided)
        est = sum(c["estimate_amount"] or 0 for c in decided if c["payable_amount"])
        last_date = max(c["intimation_date"] for c in claims)[:10]

        _desk = {
            "computed_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
            "compute_seconds": round(time.time() - t, 1),
            "claims": len(claims),
            "open": sum(v for k, v in by_status.items() if k not in ("settled", "rejected")),
            "stages": [{"stage": s, "count": by_status.get(s, 0)} for s in STAGES],
            "payout_match": {"ok": pay_ok, "of": len(decided)},
            "approver_match": {"ok": appr_ok, "of": len(decided)},
            "reported_on_time": {"ok": on_time, "of": checked},
            "authority": [{"role": ROLE_NAME.get(k, k), "count": v} for k, v in authority.most_common()],
            "per_month": [{"month": m, "count": months[m]} for m in sorted(months)],
            "data_until": last_date,
            "approved_value": paid,
            "average_payable": round(paid / len(decided)) if decided else None,
            "payable_vs_estimate": round(paid / est, 3) if est else None,
            "median_days_to_settle": statistics.median(settled_days) if settled_days else None,
            "fraud_flagged": sum(1 for c in claims if c["fraud_flag"]),
            "referred": by_status.get("referred", 0),
        }
        return _desk


def report(rules, db) -> dict:
    return {"desk": desk(rules, db), "live": LIVE.snapshot(), "measured": MEASURED}
