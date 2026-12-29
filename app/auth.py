"""Sign-in for the desk: who you are is proven by a password, what you may see comes from the database.

Credentials
  Salted PBKDF2-SHA256 hashes only, never passwords. Loaded from AUTH_USERS_JSON (a JSON string, e.g. from
  Secret Manager on Cloud Run) or else the git-ignored file AUTH_USERS_FILE (default app/users.local.json):
      {"ST-031": {"salt": "<hex>", "hash": "<hex>", "iterations": 310000}, ...}
  Create or change one with:  python tools/set_password.py ST-031
  The file holds no roles: a role always comes from the staff or customers table.

Sessions
  A signed token: base64url(JSON {sub, exp}) + "." + HMAC-SHA256, keyed by AUTH_SECRET. Without AUTH_SECRET a
  random key is made at start, so sessions end on restart and are not shared between instances.

Requests
  /ask uses the token's identity when one is sent. Without a token it keeps accepting the user in the body (the
  official scorer sends one), unless AUTH_REQUIRED=true. /kpi always needs a manager's token.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

ITERATIONS = 310_000
SESSION_SECONDS = int(os.environ.get("AUTH_SESSION_SECONDS", 8 * 3600))
MAX_FAILURES, LOCK_SECONDS = 5, 300
APP_DIR = os.path.dirname(os.path.abspath(__file__))
USERS_FILE = os.environ.get("AUTH_USERS_FILE", os.path.join(APP_DIR, "users.local.json"))

_secret_env = os.environ.get("AUTH_SECRET", "")
SECRET = _secret_env.encode() if _secret_env else secrets.token_bytes(32)
EPHEMERAL_SECRET = not _secret_env
REQUIRED = os.environ.get("AUTH_REQUIRED", "").strip().lower() == "true"


def hash_password(password: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> dict:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return {"salt": salt.hex(), "hash": digest.hex(), "iterations": iterations}


def load_users() -> dict:
    raw = os.environ.get("AUTH_USERS_JSON")
    if raw:
        return json.loads(raw)
    if os.path.exists(USERS_FILE):
        with open(USERS_FILE, encoding="utf-8") as f:
            return json.load(f)
    return {}


_DUMMY = hash_password(secrets.token_hex(8))  # compared when the ID is unknown, so timing does not reveal it
_fail_lock = threading.Lock()
_failures: dict[str, list[float]] = {}


def _locked(uid: str) -> bool:
    now = time.time()
    with _fail_lock:
        recent = [t for t in _failures.get(uid, []) if now - t < LOCK_SECONDS]
        _failures[uid] = recent
        return len(recent) >= MAX_FAILURES


def _fail(uid: str):
    with _fail_lock:
        _failures.setdefault(uid, []).append(time.time())


def check_password(users: dict, uid: str, password: str) -> bool:
    rec = users.get(uid) or _DUMMY
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(rec["salt"]), int(rec.get("iterations", ITERATIONS)))
    return hmac.compare_digest(digest.hex(), rec["hash"]) and uid in users


def verify_login(uid: str, password: str) -> tuple[bool, str]:
    """(ok, reason). One message for an unknown ID and a wrong password."""
    uid = (uid or "").strip().upper()
    if _locked(uid):
        return False, "Too many attempts. Try again in a few minutes."
    if check_password(load_users(), uid, password or ""):
        with _fail_lock:
            _failures.pop(uid, None)
        return True, ""
    _fail(uid)
    return False, "Wrong ID or password."


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def issue(uid: str) -> tuple[str, int]:
    exp = int(time.time()) + SESSION_SECONDS
    body = _b64(json.dumps({"sub": uid, "exp": exp}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(SECRET, body.encode(), hashlib.sha256).digest())
    return f"{body}.{sig}", exp


def subject(token: str) -> str | None:
    """The signed-in user ID, or None for a missing, tampered or expired token."""
    try:
        body, sig = token.split(".", 1)
        good = _b64(hmac.new(SECRET, body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(sig, good):
            return None
        claims = json.loads(_unb64(body))
        return claims["sub"] if claims.get("exp", 0) > time.time() else None
    except Exception:
        return None


def bearer(header: str | None) -> str | None:
    if header and header.lower().startswith("bearer "):
        return header[7:].strip()
    return None


def profile(db, uid: str) -> dict | None:
    """Who this ID is, from the database. `role` is what the assistant uses; `db_role` is the record's own."""
    row = db.one("SELECT staff_id AS id, full_name AS name, role FROM staff WHERE staff_id=?", (uid,))
    if row:
        db_role = row["role"]
        role = {"claims_executive": "claims_executive", "claims_manager": "claims_manager",
                "head_of_claims": "claims_manager"}.get(db_role)
        if not role:
            return None  # surveyors and other staff do not use the desk assistant
        return {"id": uid, "name": row["name"], "role": role, "db_role": db_role}
    row = db.one("SELECT customer_id AS id, full_name AS name FROM customers WHERE customer_id=?", (uid,))
    if row:
        return {"id": uid, "name": row["name"], "role": "customer", "db_role": "customer"}
    return None
