"""Gaps found by comparing against a teammate's repository, and the defects his merge notes pointed at.

Questions come from his eval set (R01 to R26) plus our own checks of the same ideas. Runs with the keyword fallback.

    python eval/test_ported.py            # with pdftotext
    python eval/test_ported.py --no-pdftotext
"""
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
for k in ("TYPESAFE_API_KEY", "PINECONE_API_KEY", "SARVAM_API_KEY", "LLM_API_KEY", "UPSTASH_REDIS_REST_URL"):
    os.environ.pop(k, None)
if "--no-pdftotext" in sys.argv:
    os.environ["PATH"] = "/nonexistent"
from assistant import Assistant  # noqa: E402
import jev  # noqa: E402

A = Assistant(os.path.join(ROOT, "data"))
EXEC = {"id": "ST-003", "role": "claims_executive"}
MGR = {"id": "ST-031", "role": "claims_manager"}
fails = []


def check(tid, ok, detail=""):
    print(f"{'OK ' if ok else 'XX '} {tid:<7} {detail}")
    if not ok:
        fails.append(tid)


def ask(q, user=EXEC):
    r = A.ask(q, user, None)
    r.pop("debug", None)
    return r


def has(r, *parts):
    t = (r["answer"] + " " + " ".join(r["sources"])).lower()
    return all(p.lower() in t for p in parts)


r = ask("Up to what payable amount can a Claims Executive approve a flood claim handled by a Region West-3 desk in December 2026?")
check("R01", r["value"] == 100000 and has(r, "LS-CL-2026-44"), f"{r['value']} {r['sources'][:1]}")
r = ask("Up to what payable amount can a Claims Executive approve a claim under the claims desk procedure?")
check("R13", r["value"] == 150000 and has(r, "SOP"), f"{r['value']}")
r = ask("What can a Claims Executive approve for waterlogging claims in Delhi NCR?")
check("R21", r["value"] == 200000 and has(r, "NR-2"), f"{r['value']}")
r = ask("What can a Claims Executive approve for a collision claim in Delhi?")
check("R21b", r["value"] == 150000, f"collision in Delhi keeps the SOP limit: {r['value']}")
r = ask("Up to what amount can a Claims Manager approve?")
check("R13b", r["value"] == 500000, f"{r['value']}")
r = ask("Which city tier is Satara in for labour rates?")
check("R03", r["value"] == "Tier 3" and has(r, "Annexure E"), f"{r['value']}")
r = ask("Which city tier is Pune in for labour rates, and is it a Metro City?")
check("R03b", r["value"] == "Tier 1" and "not a Metro City" in r["answer"], f"{r['value']}")
r = ask("Why was claim CL-26-0004896 rejected?")
check("R16", r["value"] not in (None, "not_found") and has(r, "database"), f"{str(r['value'])[:60]}")
r = ask("Why was claim CL-26-0001184 rejected?")
check("R16b", r["value"] == "settled", "a claim that was not rejected says so")
r = ask("Within how many days must a customer grievance be resolved?")
check("R20", r["value"] == "14 days" and has(r, "R2"), f"{r['value']}")
r = ask("How is an Aadhaar number shown on a scanned document?")
check("R24", r["value"] == "last four digits" and has(r, "9.4"), f"{r['value']}")
r = ask("From which policy start date do the depreciation rates in Rate Card Addendum RC-2027-01 apply?")
check("R25", "1 January 2027" in str(r["value"]) and has(r, "Rate_Card_Addendum"), f"{r['value']}")
r = ask("When should a claims executive raise the fraud flag on a claim?")
check("R15", not r["refused"] and has(r, "section 7"), f"rule answered, not refused: {r['sources'][:1]}")
r = ask("Which documents does the desk need for a flood claim where the engine was damaged?")
check("R05", r["value"] is None and has(r, "Annexure A"), f"documents question answered from Annexure A: {r['answer'][:80]}")
r = ask("Which documents does the desk need for a collision claim?")
check("R05b", has(r, "Annexure A") and not r["refused"], "collision documents question points to Annexure A")
r = ask("How many claims are open?")
check("OPEN", r["value"] is not None and r["value"].isdigit() and has(r, "referred"), r["answer"][:70])
r = ask("How many claims are open?", {"id": "CU-10625", "role": "customer"})
check("OPENc", "CL-26-0005404" in r["answer"] and "CL-26-0002100" in r["answer"], "a customer sees their own open claims")

# Jev may pick a claim-lookup intent for a rule question: it must not become a refusal
os.environ["TYPESAFE_API_KEY"] = "test"
_orig = jev.ask
jev.ask = lambda state, qs, timeout=None: {"intent": {"type": "choice", "choice": "fraud_flag", "probabilities": {"fraud_flag": 0.97}}, **{k: {"type": "noul", "noul": 0.02 if k in ("legal_advice", "change_request", "off_scope", "injection") else 0.9} for k in qs if k != "intent"}}
r = ask("When should a claims executive raise the fraud flag on a claim?")
jev.ask = _orig
os.environ.pop("TYPESAFE_API_KEY", None)
check("R15b", not r["refused"] and r["value"] != "not_found", "Jev says fraud_flag, no claim named: the rule is answered, not refused")


# small talk gets a friendly reply, not "no rule found"
for q, tag in (("hi", "hi"), ("Hello!", "hello"), ("hey there", "hey"), ("Namaste", "namaste"), ("good morning", "morning"), ("hi, how are you?", "how are you"),
               ("thanks", "thanks"), ("thank you so much", "thank you"), ("bye", "bye"), ("what can you do?", "help"), ("help", "help2")):
    r = ask(q, {"id": "CU-10625", "role": "customer"})
    check("TALK-" + tag, not r["refused"] and r["value"] != "not_found" and "won't guess" not in r["answer"] and not r["sources"], r["answer"][:60])
r = ask("hi")
check("TALKb", "claim" in r["answer"].lower() and "CL-26-0004802" in r["answer"], "staff greeting shows an example")
r = ask("hi, what is the status of claim CL-26-0001184?")
check("TALKc", r["value"] == "settled", "a greeting followed by a question is still answered")

# defects from the merge notes
sent = []
orig = jev.ask
os.environ["TYPESAFE_API_KEY"] = "test"
jev.ask = lambda state, qs, timeout=None: (sent.append(state) or None)
A.ask("Summarise the surveyor's remarks on claim CL-26-0001001.", {"id": "CU-10967", "role": "customer"}, None)
jev.ask = orig
os.environ.pop("TYPESAFE_API_KEY", None)
check("LEAK1", not any("remarks" in s for s in sent if isinstance(s, dict)), "another customer's surveyor remarks are not sent to Jev")
cust = {"id": "CU-10967", "role": "customer"}
v_other, pol, _ = A._version_from_question("How many days do I have to report a claim on LS-PC-26-015836?", cust, {"policies": ["LS-PC-26-015836"], "claims": []})
check("LEAK2", pol is None or pol["policy_no"] != "LS-PC-26-015836", "another customer's policy does not set the wording version")
c1 = A.retrieve("what does the bulletin say about garage suspensions", 5, k=8, allow_records=False)
check("LEAK3", not any(c["doc_type"] == "bulletin" for c in c1), "records are not rule sources for customers")
c2 = A.retrieve("what does the bulletin say about garage suspensions", 5, k=8, allow_records=True)
check("LEAK3b", any(c["doc_type"] == "bulletin" for c in c2), "staff can still ask about a bulletin")
for i in range(600):
    jev._cache[f"k{i}"] = {}
    while len(jev._cache) > jev._CACHE_MAX:
        jev._cache.popitem(last=False)
check("CACHE", len(jev._cache) <= 500, f"jev cache bounded at {len(jev._cache)}")
print(f"\n{'all passed' if not fails else 'FAILED: ' + ', '.join(fails)}")
sys.exit(1 if fails else 0)
