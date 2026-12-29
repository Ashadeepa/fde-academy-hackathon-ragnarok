"""Create or change desk sign-in accounts. Stores salted PBKDF2 hashes only, in app/users.local.json (git-ignored).

  python tools/set_password.py ST-031                 asks for a password (not echoed) and saves its hash
  python tools/set_password.py --demo ST-003 ST-031 CU-11971
                                                      makes a random password for each ID, saves the hashes, and
                                                      writes the passwords to app/demo_logins.local.md (git-ignored,
                                                      owner-only) so the team can sign in during a demo
  python tools/set_password.py --remove ST-031        deletes an account

The ID must exist in the staff or customers table; roles always come from the database, never from this file.
For Cloud Run, store the hashes file as a secret and pass it as AUTH_USERS_JSON.
"""
from __future__ import annotations

import argparse
import getpass
import json
import os
import secrets
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "app"))
import auth  # noqa: E402

DB = os.path.join(ROOT, "data", "database", "lanesure_claims.db")
DEMO_FILE = os.path.join(ROOT, "app", "demo_logins.local.md")


def known(uid: str) -> str | None:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    try:
        row = con.execute("SELECT role FROM staff WHERE staff_id=?", (uid,)).fetchone()
        if row:
            return row[0]
        return "customer" if con.execute("SELECT 1 FROM customers WHERE customer_id=?", (uid,)).fetchone() else None
    finally:
        con.close()


def save(users: dict):
    tmp = auth.USERS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(users, f, indent=1, sort_keys=True)
    os.chmod(tmp, 0o600)
    os.replace(tmp, auth.USERS_FILE)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("ids", nargs="+")
    p.add_argument("--demo", action="store_true", help="random passwords, written to app/demo_logins.local.md")
    p.add_argument("--remove", action="store_true")
    a = p.parse_args()
    users = json.load(open(auth.USERS_FILE, encoding="utf-8")) if os.path.exists(auth.USERS_FILE) else {}
    demo_lines = []
    for uid in (i.strip().upper() for i in a.ids):
        if a.remove:
            print(f"{uid}: {'removed' if users.pop(uid, None) else 'had no account'}")
            continue
        role = known(uid)
        if role is None or role == "surveyor":
            sys.exit(f"{uid}: not a desk user in the staff or customers table")
        if a.demo:
            pw = secrets.token_urlsafe(9)
            demo_lines.append(f"| {uid} | {role} | `{pw}` |")
        else:
            pw = getpass.getpass(f"New password for {uid} ({role}): ")
            if len(pw) < 10:
                sys.exit("Use at least 10 characters.")
            if getpass.getpass("Again: ") != pw:
                sys.exit("The two passwords differ.")
        users[uid] = auth.hash_password(pw)
        print(f"{uid}: saved ({role})")
    save(users)
    if demo_lines:
        old = open(DEMO_FILE, encoding="utf-8").read().splitlines()[4:] if os.path.exists(DEMO_FILE) else []
        keep = [l for l in old if l.startswith("| ") and l.split("|")[1].strip() not in {x.split("|")[1].strip() for x in demo_lines}]
        with open(DEMO_FILE, "w", encoding="utf-8") as f:
            f.write("# Demo sign-ins (git-ignored; do not share outside the team)\n\n| ID | Role | Password |\n|---|---|---|\n")
            f.write("\n".join(keep + demo_lines) + "\n")
        os.chmod(DEMO_FILE, 0o600)
        print(f"Demo passwords written to {DEMO_FILE}")


if __name__ == "__main__":
    main()
