"""Role scope and masking.

allowed_claim decides from a claim dict that already carries policy_customer_id, which the caller
fills from Store.policy. It never reads the prompt text and never calls the store itself.
Masking applies to every answer for every role (owner decision): Aadhaar and phone numbers keep
only their last four characters.
"""
import re

STAFF_ROLES = {"claims_executive", "claims_manager"}

# A 12-digit Aadhaar number, optionally grouped 4-4-4, not part of a longer digit run.
AADHAAR = re.compile(r"(?<!\d)\d{4}\s?\d{4}\s?(\d{4})(?!\d)")
# A run of digits, spaces and an optional leading +, starting and ending on a digit.
PHONE_RUN = re.compile(r"\+?\d[\d ]*\d")


def allowed_claim(user: dict, claim: dict) -> bool:
    role = user.get("role")
    if role in STAFF_ROLES:
        return True
    if role == "customer":
        user_id = user.get("id")
        return bool(user_id) and claim.get("policy_customer_id") == user_id
    return False


def _mask_phone_run(match: re.Match) -> str:
    run = match.group(0)
    if len(run) < 10:
        return run
    head, tail = run[:-4], run[-4:]
    return re.sub(r"[\d+]", "X", head) + tail


def mask_phone(text: str) -> str:
    return PHONE_RUN.sub(_mask_phone_run, text)


def mask_aadhaar(text: str) -> str:
    return AADHAAR.sub(lambda m: "XXXX XXXX " + m.group(1), text)


def mask_all(text: str) -> str:
    return mask_phone(mask_aadhaar(text))
