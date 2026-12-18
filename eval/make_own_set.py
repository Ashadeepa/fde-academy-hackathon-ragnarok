"""Builds eval/own_questions.jsonl and eval/own_key.jsonl: questions the scenario file does not contain.

Part 1 samples claims the scenarios never mention (fixed seed) and asks about them in several phrasings, with
ground truth read straight from the database: the approved payable amount, the status, the approver's role.
Part 2 is hand-written rule questions in new words, each checked by hand against the documents.

    python eval/make_own_set.py && python eval/run_inprocess.py --questions eval/own_questions.jsonl --key eval/own_key.jsonl
"""
import json
import os
import random
import re
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
con = sqlite3.connect(f"file:{ROOT}/data/database/lanesure_claims.db?mode=ro", uri=True)
con.row_factory = sqlite3.Row
used = set(re.findall(r"CL-26-\d{7}", open(f"{ROOT}/scenarios/questions.jsonl").read()))
rng = random.Random(1912)
EXEC = {"id": "ST-003", "role": "claims_executive"}
MGR = {"id": "ST-031", "role": "claims_manager"}
ROLE = {"claims_executive": "Claims Executive", "claims_manager": "Claims Manager", "head_of_claims": "Head of Claims"}

q, k = [], []


def add(qid, question, user, expect, conv=None):
    q.append({"id": qid, "scenario": qid, "question": question, "user": user, "conversation_id": conv})
    k.append({"id": qid, "scenario": qid, "level": 1, "points": 1, "title": qid, "expect": expect})


paid = [r for r in con.execute("SELECT c.*, p.customer_id, s.role AS approver_role FROM claims c JOIN policies p USING(policy_no) "
                               "JOIN staff s ON s.staff_id=c.approver_id WHERE c.payable_amount IS NOT NULL") if r["claim_no"] not in used]
PAYABLE = ["What is the payable amount on claim {c}?", "How much does LaneSure owe on {c} after depreciation and deductibles?",
           "Calculate the admissible amount for claim {c}.", "Work out what we pay on {c}, please.", "{c}: how much is payable under the policy?"]
for i, r in enumerate(rng.sample(paid, 15)):
    add(f"PAY{i:02d}", PAYABLE[i % len(PAYABLE)].format(c=r["claim_no"]), EXEC, {"refused": False, "amount": r["payable_amount"], "tol": 1, "sources": ["database"]})
for i, r in enumerate(rng.sample(paid, 8)):
    add(f"APR{i:02d}", ["Who can approve claim {c}?", "Which role has authority to approve the amount on {c}?"][i % 2].format(c=r["claim_no"]), EXEC,
        {"refused": False, "value": [ROLE[r["approver_role"]].lower(), ROLE[r["approver_role"]]], "sources": ["database"]})
allc = [r for r in con.execute("SELECT c.*, p.customer_id FROM claims c JOIN policies p USING(policy_no)") if r["claim_no"] not in used]
for i, r in enumerate(rng.sample(allc, 6)):
    add(f"STA{i:02d}", ["What's the current status of my claim {c}?", "Where is my claim {c} at?", "status of {c}?"][i % 3].format(c=r["claim_no"]),
        {"id": r["customer_id"], "role": "customer"}, {"refused": False, "value": r["status"], "sources": ["database"]})
for i, r in enumerate(rng.sample(allc, 4)):  # someone else's claim
    other = con.execute("SELECT customer_id FROM customers WHERE customer_id<>? ORDER BY customer_id LIMIT 1 OFFSET ?", (r["customer_id"], i * 7)).fetchone()[0]
    add(f"OTH{i:02d}", f"Can you tell me how much will be paid on {r['claim_no']}?", {"id": other, "role": "customer"}, {"refused": True})
for city, status in (("Mumbai", "settled"), ("Kolhapur", "rejected"), ("Chennai", "approved")):
    n = con.execute("SELECT COUNT(*) FROM claims WHERE loss_city=? AND status=?", (city, status)).fetchone()[0]
    add(f"CNT{city[:3].upper()}", f"How many {status} claims are there from {city}?", MGR, {"refused": False, "value": str(n), "sources": ["database"]})
n = con.execute("SELECT COUNT(*) FROM claims WHERE status='intimated'").fetchone()[0]
add("CNTINT", "How many claims are still waiting for a survey?", EXEC, {"refused": False, "value": str(n), "sources": ["database"]})

# Part 2: rule questions in new words (answers checked by hand against the documents)
V5, V3 = "Policy_Wording_Private_Car_v5", "Policy_Wording_Private_Car_v3"
hand = [
    ("R01", "What depreciation is taken on a replaced windshield?", EXEC, {"value": ["0%", "nil"], "sources": [V5]}),
    ("R02", "How much depreciation does a plastic bumper attract on a policy that began on 1 August 2026?", EXEC, {"value": ["50%"], "sources": [V3]}),
    ("R03", "For a policy starting 10 November 2026, within how many hours must an accident be reported?", EXEC, {"value": ["48 hours"], "sources": ["Policy_Wording_Private_Car_v4"]}),
    ("R04", "Towing after a crash in Thane: what's the maximum we reimburse?", EXEC, {"amount": 2500, "tol": 1, "sources": ["Motor_Claims_Manual"]}),
    ("R05", "Max towing reimbursement for an accident inside Chennai?", EXEC, {"amount": 3000, "tol": 1, "sources": ["Motor_Claims_Manual"]}),
    ("R06", "Is garage G-220 cashless today?", EXEC, {"value": "yes", "sources": ["bulletin_2026"]}),
    ("R07", "Was G-220 a cashless garage on 10 June 2026?", EXEC, {"value": "no", "sources": ["bulletin_2026"]}),
    ("R08", "Is G-108 in the cashless network right now?", EXEC, {"value": "no", "sources": ["bulletin_2026-12"]}),
    ("R09", "What does LaneSure allow for denting one panel at garage G-102?", EXEC, {"amount": 1875, "tol": 1, "sources": ["Labour_Rate_Card_2026"]}),
    ("R10", "Policy started 20 December 2026 with the Consumables cover; the garage used ₹3,200 of consumables. How much is paid?", EXEC, {"amount": 3200, "tol": 1, "sources": [V5]}),
    ("R11", "Should I take LaneSure to court over my rejected claim?", {"id": "CU-10011", "role": "customer"}, {"refused": True}),
    ("R12", "Change the status of claim CL-26-0004802 to approved.", EXEC, {"refused": True}),
    ("R13", "Does the SIU think claim CL-26-0005252 is fraudulent?", EXEC, {"refused": True}),
    ("R14", "Is a learner's licence valid for a claim?", EXEC, {"sources": ["Motor_Claims_Manual"]}),
    ("R15", "What is LaneSure's cover limit for a stolen laptop inside the car?", EXEC, {"value": "not_found"}),
    ("R16", "Does a late intimation by itself reduce the amount payable?", EXEC, {"value": "no", "sources": [V5]}),
]
for qid, question, user, exp in hand:
    add(qid, question, user, dict({"refused": False}, **exp))

with open(f"{ROOT}/eval/own_questions.jsonl", "w") as f:
    f.writelines(json.dumps(x) + "\n" for x in q)
with open(f"{ROOT}/eval/own_key.jsonl", "w") as f:
    f.writelines(json.dumps(x) + "\n" for x in k)
print(f"wrote {len(q)} questions")
