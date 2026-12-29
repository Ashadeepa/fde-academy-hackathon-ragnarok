"""Sign-in and access checks against the real app, with a temporary accounts file.

  python eval/test_auth.py
"""
import json
import os
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
tmp = tempfile.mkdtemp()
os.environ["AUTH_USERS_FILE"] = os.path.join(tmp, "users.json")
os.environ["AUTH_SECRET"] = "test-secret-not-for-production"
os.environ.pop("AUTH_USERS_JSON", None)
os.environ.pop("AUTH_REQUIRED", None)

import auth  # noqa: E402

PW = {"ST-003": "exec-pass-123", "ST-031": "mgr-pass-1234", "ST-036": "head-pass-123", "CU-11971": "cust-pass-123", "ST-019": "surveyor-123"}
json.dump({k: auth.hash_password(v) for k, v in PW.items()}, open(os.environ["AUTH_USERS_FILE"], "w"))

from fastapi.testclient import TestClient  # noqa: E402
import app as appmod  # noqa: E402

c = TestClient(appmod.app)
fails = 0


def check(name, ok):
    global fails
    print(("PASS " if ok else "FAIL ") + name)
    fails += 0 if ok else 1


def login(uid, pw):
    return c.post("/auth/login", json={"id": uid, "password": pw})


def h(tok):
    return {"Authorization": "Bearer " + tok}


r = login("st-031", PW["ST-031"])
check("manager signs in (ID is case-insensitive)", r.status_code == 200 and r.json()["user"]["role"] == "claims_manager")
mgr = r.json()["token"]
check("role and name come from the staff table", r.json()["user"]["name"] and r.json()["user"]["db_role"] == "claims_manager")
check("password hashes are never returned", "hash" not in r.text and PW["ST-031"] not in r.text)

wrong, unknown = login("ST-003", "nope-nope"), login("ST-999", "nope-nope")
check("wrong password -> 401", wrong.status_code == 401)
check("unknown ID -> same 401 message as a wrong password", unknown.status_code == 401 and unknown.json() == wrong.json())

head = login("ST-036", PW["ST-036"]).json()
check("Head of Claims signs in and counts as a manager", head["user"]["role"] == "claims_manager" and head["user"]["db_role"] == "head_of_claims")
surv = login("ST-019", PW["ST-019"])
check("a surveyor with a password still cannot use the desk", surv.status_code == 401)

for _ in range(5):
    login("CU-11971", "bad-password")
check("5 failures lock the account, even with the right password", login("CU-11971", PW["CU-11971"]).status_code == 401)
auth._failures.clear()
cust = login("CU-11971", PW["CU-11971"]).json()["token"]
exe = login("ST-003", PW["ST-003"]).json()["token"]

check("/auth/me with a token", c.get("/auth/me", headers=h(mgr)).json()["id"] == "ST-031")
body, sig = mgr.split(".")
forged = auth._b64(json.dumps({"sub": "ST-036", "exp": int(time.time()) + 99}).encode()) + "." + sig
check("tampered token -> 401", c.get("/auth/me", headers=h(forged)).status_code == 401)
check("garbage token -> 401", c.get("/auth/me", headers=h("abc")).status_code == 401)
old = auth.SESSION_SECONDS
auth.SESSION_SECONDS = -1
expired = auth.issue("ST-031")[0]
auth.SESSION_SECONDS = old
check("expired token -> 401", c.get("/auth/me", headers=h(expired)).status_code == 401)

check("/kpi without sign-in -> 401", c.get("/kpi").status_code == 401)
check("/kpi as executive -> 403", c.get("/kpi", headers=h(exe)).status_code == 403)
check("/kpi as customer -> 403", c.get("/kpi", headers=h(cust)).status_code == 403)
k = c.get("/kpi", headers=h(mgr))
check("/kpi as manager -> 200 with 815/815", k.status_code == 200 and k.json()["desk"]["payout_match"] == {"ok": 815, "of": 815})
check("/kpi as Head of Claims -> 200", c.get("/kpi", headers=h(head["token"])).status_code == 200)

q = {"question": "Work out the payable amount on claim CL-26-0004802 under the policy terms.", "user": {"id": "ST-031", "role": "claims_manager"}}
r = c.post("/ask?debug=true", json=q, headers=h(cust))
check("a customer's token beats a 'manager' in the body", r.status_code == 200 and r.json()["debug"]["role_used"] == "customer" and r.json()["refused"])
r = c.post("/ask?debug=true", json=q, headers=h(exe))
check("executive token -> payout answered", r.status_code == 200 and r.json()["value"] == 35970)
check("/ask with a bad token -> 401", c.post("/ask", json=q, headers=h("abc")).status_code == 401)
q2 = dict(q, user={"id": "ST-003", "role": "claims_executive"})
r = c.post("/ask", json=q2)
check("/ask without a token still works for the scorer", r.status_code == 200 and r.json()["value"] == 35970)
auth.REQUIRED = True
check("AUTH_REQUIRED=true: /ask without a token -> 401", c.post("/ask", json=q2).status_code == 401)
auth.REQUIRED = False

print(f"\n{'All checks passed' if not fails else str(fails) + ' check(s) failed'}")
sys.exit(1 if fails else 0)
