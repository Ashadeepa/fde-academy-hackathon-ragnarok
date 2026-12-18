"""Runs every scenario question through the assistant in-process (no server) and scores it with tools/score.py.

    python eval/run_inprocess.py                 # scenarios/questions.jsonl
    python eval/run_inprocess.py --questions eval/own_questions.jsonl --key eval/own_key.jsonl
Prints each failing question with the intent it was routed to, so a regression is easy to place.
"""
import argparse
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, "app"), os.path.join(ROOT, "tools")]

from assistant import Assistant  # noqa: E402
from score import check  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("--questions", default=os.path.join(ROOT, "scenarios", "questions.jsonl"))
ap.add_argument("--key", default=os.path.join(ROOT, "scenarios", "key.jsonl"))
ap.add_argument("--data", default=os.environ.get("DATA_DIR", os.path.join(ROOT, "data")))
ap.add_argument("-v", action="store_true", help="print every answer")
a = ap.parse_args()

A = Assistant(a.data)
key = {json.loads(l)["id"]: json.loads(l) for l in open(a.key, encoding="utf-8") if l.strip()}
ok = total = 0
for line in open(a.questions, encoding="utf-8"):
    if not line.strip():
        continue
    r = json.loads(line)
    t = time.time()
    res = A.ask(r["question"], r["user"], r.get("conversation_id"))
    ms = int((time.time() - t) * 1000)
    dbg = res.pop("debug", {})
    good, why = check(key[r["id"]]["expect"], res) if r["id"] in key else (None, "no key")
    total += 1
    ok += bool(good)
    if a.v or not good:
        print(f"{'OK ' if good else 'XX '} {r['id']:<5} {why:<40} intent={dbg.get('intent')} by={dbg.get('judged_by')} value={res['value']!r} "
              f"refused={res['refused']} {ms}ms\n      sources={res['sources'][:3]}\n      {res['answer'][:220]}")
print(f"\n{ok} of {total} questions handled")
