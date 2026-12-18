"""Recall@k of the deciding clause, for 20 document questions with a hand-labelled gold clause.

Compares three retrieval settings over the same BM25 index:
  raw       BM25 over every chunk (drafts, archive, other insurers, all wording versions)
  status    + drop chunks that are not in force (draft, archived, proposed, under review, other insurer, summary)
  full      + one governing wording version (clause A2) and no records/bulletins as rule sources  (what /ask uses)
  hybrid    + Pinecone dense search fused by reciprocal rank fusion (needs PINECONE_API_KEY)
With TYPESAFE_API_KEY set and --jev, it also reports the Jev rerank.

    python eval/retrieval_recall.py
"""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import jev  # noqa: E402
from assistant import Assistant  # noqa: E402
from ingest import TODAY  # noqa: E402

GOLD = [
    ("Under the current wording, how soon must an own-damage claim be intimated?", "Policy_Wording_Private_Car_v5", "clause F1"),
    ("What depreciation applies to fibreglass parts?", "Policy_Wording_Private_Car_v5", "Schedule A"),
    ("Is the No Claim Bonus reduced by one slab after a paid claim?", "Policy_Wording_Private_Car_v5", "clause G2"),
    ("How often must the desk update a customer while a claim is open?", "04_Claims_Desk_SOP", "section 6"),
    ("The original RC is lost. What can the customer give instead?", "Motor_Claims_Manual", "section 3.4"),
    ("What does the Engine Protect add-on pay for?", "Addon_Covers_Wording", "clause P1"),
    ("Does Nil Depreciation cover tyres and batteries?", "Addon_Covers_Wording", "clause N2"),
    ("How many claims a year does Nil Depreciation apply to?", "Addon_Covers_Wording", "clause N3"),
    ("What is the towing reimbursement limit?", "Motor_Claims_Manual", "section 7.3"),
    ("Does a night-time loss need a physical survey?", "Motor_Claims_Manual", "section 4.7"),
    ("What happens when the odometer reading is above 1,50,000 km?", "Motor_Claims_Manual", "section 4.6"),
    ("Within how many days must a grievance be resolved?", "Grievance_Redressal_Policy", "clause R2"),
    ("Is there a cap on consumables under the Consumables add-on?", "Policy_Wording_Private_Car_v5", "clause C4A"),
    ("When is a claim settled as a constructive total loss?", "Policy_Wording_Private_Car_v5", "clause C7"),
    ("Who may LaneSure discuss a claim with?", "Policy_Wording_Private_Car_v5", "clause F2"),
    ("What should the desk do with a fax that cannot be read?", "Motor_Claims_Manual", "section 2.8"),
    ("How is the labour rate for a garage worked out?", "Motor_Claims_Manual", "section 12.2"),
    ("Which cities count as Metro Cities?", "Motor_Claims_Manual", "section 1.14"),
    ("Are other insurers' policy wordings a source of LaneSure's rules?", "Motor_Claims_Manual", "section 2.7"),
    ("What is the compulsory deductible for a car above 1,500 cc?", "Policy_Wording_Private_Car_v5", "Schedule B"),
]
# paraphrases that share few words with the clause that decides them
PARA = [
    ("My car got wrecked so badly that fixing it costs more than it's worth. What happens?", "Policy_Wording_Private_Car_v5", "clause C7"),
    ("How quickly do I need to let you know after a crash?", "Policy_Wording_Private_Car_v5", "clause F1"),
    ("Will I lose my no-claims discount if you pay out?", "Policy_Wording_Private_Car_v5", "clause G2"),
    ("The car stalled in a flooded road and the motor seized. Is that covered?", "Policy_Wording_Private_Car_v5", "clause E4"),
    ("Can my son ask about my claim on my behalf?", "Motor_Claims_Manual", "section 9.5"),
    ("Do you knock money off for wear on the workshop's labour charges?", "Motor_Claims_Manual", "section 5.3"),
    ("The car was hit around midnight. Can the garage just send pictures?", "Motor_Claims_Manual", "section 4.7"),
    ("The meter shows a huge mileage, looks like a taxi. What should the desk do?", "Motor_Claims_Manual", "section 4.6"),
    ("Is Thane counted as part of Mumbai for the higher tow limit?", "Motor_Claims_Manual", "section 1.14"),
    ("A paper on file is all smudged and can't be read. Can we guess what it says?", "Motor_Claims_Manual", "section 2.8"),
]


def hit(chunks, file_part, loc, k):
    return any(file_part in c["file"] and c["locator"] == loc for c in chunks[:k])


def raw(A, q, k):
    toks = A._tok(q)
    toks += [s for t in toks for s in A.SYN.get(t, [])]
    sc = A.bm25.get_scores(toks)
    return [A.idx_chunks[i] for i in sorted(range(len(sc)), key=lambda i: -sc[i])[:k]]


def status_only(A, q, k):
    return [c for c in raw(A, q, 60) if c["status"] == "in_force"][:k]


def rerank(A, q, cands):
    state = {"question": q, "passages": {f"p{i}": f"[{c['file']}, {c['locator']}] {c['text'][:900]}" for i, c in enumerate(cands)}}
    a = jev.ask(state, {f"p{i}": jev.noul(f"Does passage `passages.p{i}` state the rule that answers the question for LaneSure?") for i in range(len(cands))})
    if not a:
        return cands
    return sorted(cands, key=lambda c: -(jev.p(a, f"p{cands.index(c)}") or 0))


import time  # noqa: E402

A = Assistant(os.environ.get("DATA_DIR", os.path.join(ROOT, "data")))
v = A.kb.wording_for_start(TODAY)
t0 = time.time()
while A.vectors.status()["enabled"] and not A.vectors.ready and not A.vectors.error and time.time() - t0 < 180:
    time.sleep(2)


def bm25_only(q):
    os.environ["RETRIEVAL"] = "bm25"
    try:
        return A.retrieve(q, v, k=10)
    finally:
        os.environ.pop("RETRIEVAL", None)


settings = {"raw BM25": lambda q: raw(A, q, 10), "+ status filter": lambda q: status_only(A, q, 10),
            "+ version and source-type filter": bm25_only}
if A.vectors.ready:
    settings["+ Pinecone dense, RRF (hybrid)"] = lambda q: A.retrieve(q, v, k=10)
if jev.enabled() and "--jev" in sys.argv:
    settings["+ Jev Noul rerank"] = lambda q: rerank(A, q, A.retrieve(q, v, k=10))
for title, gold in (("20 labelled questions", GOLD), ("10 paraphrased questions", PARA)):
    print(f"\n{'setting':<34} recall@1  recall@5  ({title})")
    for name, fn in settings.items():
        res = [fn(q) for q, _, _ in gold]
        r1 = sum(hit(r, f, l, 1) for r, (_, f, l) in zip(res, gold)) / len(gold)
        r5 = sum(hit(r, f, l, 5) for r, (_, f, l) in zip(res, gold)) / len(gold)
        print(f"{name:<34} {r1:>7.0%}  {r5:>8.0%}")
if "-v" in sys.argv:
    for q, f, l in GOLD:
        r = A.retrieve(q, v, k=5)
        print(("HIT " if hit(r, f, l, 5) else "MISS"), q, "->", [f"{c['file'].split('/')[-1][:24]} {c['locator']}" for c in r[:3]])
