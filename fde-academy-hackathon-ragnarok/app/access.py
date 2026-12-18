"""Role scope and masking.

allowed_claim decides from a claim dict that already carries policy_customer_id, which the caller
fills from Store.policy. It never reads the prompt text and never calls the store itself.
Masking applies to every answer for every role (owner decision): Aadhaar numbers, phone numbers
and email addresses keep only their last four characters.
"""
import hashlib
import hmac
import re

STAFF_ROLES = {"claims_executive", "claims_manager"}

# A 12-digit Aadhaar number, optionally grouped 4-4-4, not part of a longer digit run.
AADHAAR = re.compile(r"(?<!\d)\d{4}\s?\d{4}\s?(\d{4})(?!\d)")
# A run of digits, spaces and an optional leading +, starting and ending on a digit.
PHONE_RUN = re.compile(r"\+?\d[\d ]*\d")
# A phone number in any form the data room writes one: an optional country code (+91), then optional mask
# characters (•, * or two or more X) left by an earlier masking, then the digits. "+91 ••••• 41692" is one.
_PHONE = re.compile(r"(?:\+\d{1,3}[ \-]?)?(?:[•*][•* ]*|X{2,}[X ]*)?\d[\d ]*\d")
_PHONE_MASKS = re.compile(r"[+•*X]")
# An email address; the domain must end on a word character, so a full stop after it is left out.
EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# Internal records a customer never reads: approval emails, IT tickets, helpline calls, the per-claim scans
# (authorisation letters, chat screenshots, surveyor field notes, faxes) and the SIU file. Matched against
# the chunk's file name.
INTERNAL_RECORDS = ("12_Approval_Emails", "13_Helpline_Call_Transcripts", "24_IT_Service_Desk_Export",
                    "helpline_recording", "Authorisation_", "chat_screenshot_", "_field_note", "fax_", "23_SIU_")
# A claim, policy, customer or survey identifier in document text, in any case, with its parts joined by
# nothing or by spaces, hyphens, en dashes, underscores or slashes (scans and typed text vary).
_SEP = r"[\s\-–_/]{0,3}"
IDENTIFIER = re.compile(rf"(?i)(?<![a-z0-9])(?:(CL){_SEP}(\d{{2}}){_SEP}(\d{{7}})"
                        rf"|(LS){_SEP}(PC){_SEP}(\d{{2}}){_SEP}(\d{{6}})"
                        rf"|(CU){_SEP}(\d+)"
                        rf"|(SV){_SEP}(\d{{2}}){_SEP}(\d{{7}}))(?!\d)")


def allowed_claim(user: dict, claim: dict) -> bool:
    role = user.get("role")
    if role in STAFF_ROLES:
        return True
    if role == "customer":
        user_id = user.get("id")
        return bool(user_id) and claim.get("policy_customer_id") == user_id
    return False


def customer_may_read(source: str, text: str, own_ids: set[str]) -> bool:
    """Whether a chunk may be answer context for a customer: not an internal record, and every claim,
    policy or customer identifier it names is the customer's own."""
    if any(name in source for name in INTERNAL_RECORDS):
        return False
    own = {canonical(i) for i in own_ids if i}
    return all(canonical(m.group(0)) in own for m in IDENTIFIER.finditer(text))


def canonical(identifier: str) -> str:
    """An identifier in its database form, such as CL-26-0001184; anything else upper-cased as is."""
    m = IDENTIFIER.fullmatch(identifier.strip())
    return "-".join(p.upper() for p in m.groups() if p) if m else identifier.strip().upper()


def phone_hmac(phone: str, key: str) -> str:
    """Keyed HMAC-SHA256 of a phone number, so a letter's mobile can be matched to customers.phone without
    storing the number. Normalised as in the letter rule: spaces and a leading +91 removed, digits only."""
    digits = re.sub(r"\D", "", re.sub(r"\s", "", phone).removeprefix("+91"))
    return hmac.new(key.encode("utf-8"), digits.encode("ascii"), hashlib.sha256).hexdigest()


def last_four(value: str | None) -> str:
    """The last four digits of a phone or ID number: all that any role is shown (owner ruling 4)."""
    return re.sub(r"\D", "", value or "")[-4:]


def phone_numbers(text: str) -> list[str]:
    """The phone numbers in text: digit runs of 10 or more characters that are not Aadhaar numbers."""
    return [m.group(0) for m in PHONE_RUN.finditer(AADHAAR.sub(" ", text)) if len(m.group(0)) >= 10]


def _mask_phone_run(match: re.Match) -> str:
    """Every digit but the last four becomes X, and so does a leading +. A run is a phone number when it is
    10 or more characters long, has 10 or more digits, or is partly masked already and still shows more
    than four digits (owner ruling: the last four, for every role)."""
    run = match.group(0)
    digits = [i for i, ch in enumerate(run) if ch.isdigit()]
    partly_masked = bool(_PHONE_MASKS.search(run))
    if not (len(run) >= 10 or len(digits) >= 10 or (partly_masked and len(digits) > 4)):
        return run
    keep = set(digits[-4:])
    return "".join("X" if (ch.isdigit() and i not in keep) or ch == "+" else ch for i, ch in enumerate(run))


def mask_phone(text: str) -> str:
    return _PHONE.sub(_mask_phone_run, text)


def mask_aadhaar(text: str) -> str:
    return AADHAAR.sub(lambda m: "XXXX XXXX " + m.group(1), text)


def mask_email(text: str) -> str:
    return EMAIL.sub(lambda m: "X" * (len(m.group(0)) - 4) + m.group(0)[-4:], text)


def mask_all(text: str) -> str:
    return mask_phone(mask_aadhaar(mask_email(text)))
