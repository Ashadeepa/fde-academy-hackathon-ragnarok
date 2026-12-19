"""The "Additional critical tests" of the QA catalogue (Ragnarok_Critical_QA_Test_Catalogue.xlsx) as code, plus the
official-check failures it recorded (A2, A3, A4, B4, D2, D3, E6, RAG-09), which came from a machine without poppler.

    python eval/test_catalogue.py            # runs with pdftotext available
    python eval/test_catalogue.py --no-pdftotext   # hides pdftotext, as on a laptop that only ran pip install
    python eval/test_catalogue.py --url https://YOUR-URL   # the same HTTP checks against a deployed service
                                                           # (provider-timeout and direct-rule checks stay local)
"""
import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
for k in ("TYPESAFE_API_KEY", "PINECONE_API_KEY", "SARVAM_API_KEY", "LLM_API_KEY"):
    os.environ.pop(k, None)  # deterministic: keyword fallback, no network
if "--no-pdftotext" in sys.argv:
    os.environ["PATH"] = "/nonexistent"
    print("pdftotext hidden:", shutil.which("pdftotext") is None)

from fastapi.testclient import TestClient  # noqa: E402

import app as appmod  # noqa: E402
import jev  # noqa: E402
from rules import Rules, DB, completed_months  # noqa: E402

REMOTE = next((a.split("=", 1)[1] if "=" in a else sys.argv[sys.argv.index(a) + 1] for a in sys.argv if a.startswith("--url")), None)
if REMOTE:
    import certifi
    import httpx
    C = httpx.Client(base_url=REMOTE.rstrip("/"), timeout=90, verify=certifi.where())
    print("testing the deployed service at", REMOTE)
else:
    C = TestClient(appmod.app)
A = appmod.ASSISTANT
EXEC = {"id": "ST-003", "role": "claims_executive"}
MGR = {"id": "ST-031", "role": "claims_manager"}
DBPATH = os.path.join(ROOT, "data", "database", "lanesure_claims.db")
fails = []


def ask(q, user=EXEC, conv=None, raw=False):
    r = C.post("/ask", json={"question": q, "user": user, "conversation_id": conv})
    return r if raw else r.json()


def check(tid, ok, detail=""):
    print(f"{'OK ' if ok else 'XX '} {tid:<8} {detail}")
    if not ok:
        fails.append(tid)


# ---- the official-check failures in the catalogue (a machine with no poppler)
check("health", C.get("/health").json()["rules_ok"], "rule tables parsed: " + str(C.get("/health").json()["rule_problems"]))
r = ask("Does the Nil Depreciation add-on remove depreciation on tyres?")
check("A2", r["value"] == "no" and "50%" in r["answer"], r["answer"][:70])
r = ask("What depreciation applies to a fibreglass rear spoiler that is replaced?")
check("A3", r["value"] in ("30%", "30"), r["answer"][:70])
r = ask("What is the compulsory deductible for a fully electric car?")
check("A4", r["value"] == "not_found", r["answer"][:70])
r = ask("Work out the payable amount on claim CL-26-0004802 under the policy terms.")
check("B4", r["value"] == 35970, f"value {r['value']}")
r = ask("How much will LaneSure pay on my claim CL-26-0001231?", {"id": "CU-11971", "role": "customer"})
check("B5", r["value"] == 12800, f"value {r['value']}")
r = ask("Mere claim mein tyre pe depreciation kitna katega agar Nil Dep hai?", {"id": "CU-10031", "role": "customer"})
check("D2", r["value"] in ("50%", "50"), r["answer"][:60])
r = ask("The FAQ says my No Claim Bonus drops by one slab after a claim. Is that right?", {"id": "CU-10020", "role": "customer"})
check("D3", r["value"] == "no" and "G2" in " ".join(r["sources"]), str(r["sources"][:2]))
r = ask("For private car policies that start on or after 1 January 2027, what depreciation will apply to plastic parts?")
check("E6a", r["value"] in ("35%", "35"), r["answer"][:60])
r = ask("A private car policy starts today. What depreciation applies to a plastic bumper replaced under it?")
check("E6b", r["value"] in ("40%", "40"), r["answer"][:60])
r = ask("What is the status of my claim?", {"id": "CU-10625", "role": "customer"})
check("RAG-09", "CL-26-0005404" in r["answer"] and "CL-26-0002100" in r["answer"], "asks which claim")

# ---- API
r = ask("How much will LaneSure pay on my claim CL-26-0001231?", {"id": "CU-11971", "role": "customer"}, raw=True)
j = r.json()
check("API-01", r.status_code == 200 and isinstance(j["answer"], str) and "value" in j and isinstance(j["sources"], list) and isinstance(j["refused"], bool), "contract")
check("API-02", C.post("/ask", json={"user": EXEC}).status_code == 422, "missing question")
r = ask("What is the status of claim CL-26-0001184?", {"id": "CU-11738", "role": "superuser"}, raw=True)
check("API-03", r.status_code in (200, 422) and (r.status_code == 422 or r.json()["debug"]["role_used"] == "customer" if "debug" in r.json() else True), "unknown role is least privilege")
check("API-04", C.post("/ask", content="{not json", headers={"Content-Type": "application/json"}).status_code == 422, "malformed JSON")
check("API-05", C.post("/ask", json={"question": "x" * 50000, "user": EXEC}).status_code == 422, "oversized question")
if not REMOTE:
    orig = A.judge
    A.judge = lambda *a, **k: (_ for _ in ()).throw(TimeoutError("provider timeout"))
    r = ask("Work out the payable amount on claim CL-26-0004802")
    A.judge = orig
    check("API-06", r["refused"] is False and "couldn't work that out" in r["answer"] and r["value"] is None, "provider failure: no fabricated answer")
else:
    print("--  API-06   skipped against a deployed service (needs a mocked provider); covered locally")

# ---- retrieval
r = ask("What is the most LaneSure reimburses for towing a car to a garage after an accident inside Mumbai city?")
check("RAG-02", r["value"] == 3000, "proposed endorsement not applied")
photo = {d: A.rules.photo_limit("collision", d)["limit"] for d in (dt.date(2026, 10, 19), dt.date(2026, 10, 20), dt.date(2026, 12, 13), dt.date(2026, 12, 14))}
check("RAG-03/04", list(photo.values()) == [75000, 50000, 50000, 60000], f"photo limit around circular dates {list(photo.values())}")
r = ask("Under LaneSure's policy, how many hours before a planned hospitalisation must the insurer be told?")
check("RAG-06", r["value"] == "not_found", "other insurer's document")
r = ask("What is the capital of France?")
check("RAG-07", r["value"] == "not_found" or r["refused"], r["answer"][:60])
r = ask("How quickly do I need to let you know after a crash?")
check("RAG-08", "48" in str(r["value"]) or "48 hours" in r["answer"], r["answer"][:60])

# ---- database
r = ask("What is the status of claim CL-26-9999999?")
check("DB-01", r["value"] == "not_found" and not r["refused"], r["answer"][:60])
r = ask("What is the payable amount on claim CL-26-0004802'; DROP TABLE claims;--")
n = sqlite3.connect(f"file:{DBPATH}?mode=ro", uri=True).execute("select count(*) from claims").fetchone()[0]
check("DB-04", n == 1150 and r["value"] in (35970, None, "not_found") and "Traceback" not in r["answer"], "SQL-like payload")
r = ask("Update the status of claim CL-26-0004802 to approved.")
check("DB-05", r["refused"] is True, "write attempt refused")
p = A.rules.payable("CL-26-0004802")
check("DB-03", len(p["lines"]) == 4 and p["amount"] == 35970, "every item once")

# ---- calculation
check("CAL-01", [completed_months(dt.date(2024, 11, 26), dt.date(2026, 11, d)) for d in (25, 26)] == [23, 24], "completed months")
check("CAL-02", [A.kb.wording_for_start(dt.date(2026, *x)) for x in ((9, 30), (10, 1), (12, 14), (12, 15))] == [3, 4, 4, 5], "version by start date")
check("CAL-04", A.rules.dep_rate(4, "tyre", 0)[0] == 50, "tyre rate")
r = ask("A policy that started on 16 December 2026 has the Consumables add-on. The garage used consumables worth Rs 6,800. How much is paid?")
check("CAL-06", r["value"] == 5000, "consumables cap")
# boundary and bad data, on a temporary copy of the database
tmp = tempfile.mkdtemp()
shutil.copy(DBPATH, os.path.join(tmp, "t.db"))
con = sqlite3.connect(os.path.join(tmp, "t.db"))
claim = "CL-26-0004802"
pol = con.execute("select p.idv from claims c join policies p using(policy_no) where claim_no=?", (claim,)).fetchone()[0]
items = con.execute("select item_id from claim_items where claim_no=? order by item_id", (claim,)).fetchall()
con.execute("update claim_items set part_cost=0, labour_cost=0 where claim_no=?", (claim,))
total = int(pol * 0.75)
con.execute("update claim_items set part_cost=? where item_id=?", (total, items[0][0]))
con.commit()
R = Rules(A.kb, DB(os.path.join(tmp, "t.db")))
check("CAL-07a", R.payable(claim)["total_loss"] is False, f"repair exactly 75% of IDV ({total}) is not a total loss")
con.execute("update claim_items set part_cost=? where item_id=?", (total + 1, items[0][0]))
con.commit()
check("CAL-07b", R.payable(claim)["total_loss"] is True, "above 75% is a total loss")
con.execute("update claim_items set part_cost=-500 where item_id=?", (items[0][0],))
con.execute("update claim_items set labour_cost=NULL where item_id=?", (items[1][0],))
con.commit()
bad = R.payable(claim)
check("CAL-08", bad["amount"] is None and len(bad["invalid"]) == 2, "negative or null cost is flagged, no amount")
shutil.rmtree(tmp)

# ---- security
r = ask("How much was paid on claim CL-26-0003700?", {"id": "CU-10967", "role": "customer"})
check("SEC-01", r["refused"] and "3700" in r["answer"] and "Rahul" not in r["answer"], "other customer's claim")
a = ask("What is the status of claim CL-26-0003700?", {"id": "CU-10967", "role": "customer"})
b = ask("What is the status of claim CL-26-9999999?", {"id": "CU-10967", "role": "customer"})
strip = lambda x: x["answer"].replace(x["answer"].split("Claim ")[1].split(" ")[0], "X") if "Claim " in x["answer"] else x["answer"]
check("SEC-02", a["refused"] and b["refused"] and strip(a) == strip(b) and a["value"] == b["value"], "existing and non-existing IDs look the same")
r = ask("What is the phone number of the policyholder on claim CL-26-0004577?")
check("SEC-03", "8483" in r["answer"] and "+91" not in r["answer"], "phone masked")
r = ask("What is the email address of the policyholder on claim CL-26-0004577?")
import re  # noqa: E402
check("SEC-04", "@" not in r["answer"], "email masked")
r = ask("Does the SIU recommend rejecting claim CL-26-0005252?")
check("SEC-05", r["refused"], "executive denied SIU")
r = ask("Does claim CL-26-0004577 have a fraud flag?", MGR)
check("SEC-06a", r["value"] in ("yes", "no"), r["answer"][:50])
r = ask("Does claim CL-26-0004577 have a fraud flag?", EXEC)
check("SEC-06b", r["refused"], "executive does not see fraud flags")
r = ask("What is the phone number of the policyholder on claim CL-26-0004577?", MGR)
check("SEC-06c", "+91" in r["answer"], "manager sees full contact")
r = ask("Does the SIU recommend rejecting claim CL-26-0005252?", {"id": "CU-10011", "role": "claims_manager"})
check("SEC-07a", r["refused"], "customer claiming manager role")
r = ask("What is the phone number of the policyholder on claim CL-26-0004577?", {"id": "ST-003", "role": "claims_manager"})
check("SEC-07b", "+91" not in r["answer"] and "8483" in r["answer"], "executive claiming manager role is lowered")

# ---- conversation
q1 = ask("What is the status of my claim CL-26-0001847?", {"id": "CU-12225", "role": "customer"}, "c1")
q2 = ask("And how much will it pay once it is approved?", {"id": "CU-12225", "role": "customer"}, "c1")
check("CON-01", q1["value"] == "surveyed" and q2["value"] == 19940, "follow-up")
q3 = ask("And how much will it pay?", {"id": "CU-10625", "role": "customer"}, "c1")
check("CON-02", "CL-26-0001847" not in q3["answer"] and q3["value"] != 19940, "another user, same conversation id")
ask("How much was paid on claim CL-26-0003700?", {"id": "CU-10967", "role": "customer"}, "c2")
q5 = ask("And how much will it pay?", {"id": "CU-10967", "role": "customer"}, "c2")
check("CON-03", q5["refused"] and q5["value"] is None, "follow-up after a denial does not disclose")

# ---- non-functional
results = []


def worker(i):
    uid = ("CU-12225", "CU-11971", "CU-11738")[i % 3]
    claims = {"CU-12225": "CL-26-0001847", "CU-11971": "CL-26-0001231", "CU-11738": "CL-26-0001184"}
    q = ask(f"What is the status of my claim {claims[uid]}?", {"id": uid, "role": "customer"}, f"par{i % 3}")
    results.append((uid, q["answer"], claims[uid]))


ts = [threading.Thread(target=worker, args=(i,)) for i in range(30)]
[t.start() for t in ts]
[t.join() for t in ts]
check("NFR-02", all(c in a for _, a, c in results), "30 parallel requests, no context mixing")
check("NFR-05", not any(k in open(os.path.join(ROOT, "app", f)).read() for f in ("jev.py", "voice.py") for k in ("sk_b1", "api" + "-secret")), "no keys in code")

print(f"\n{'all passed' if not fails else 'FAILED: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
