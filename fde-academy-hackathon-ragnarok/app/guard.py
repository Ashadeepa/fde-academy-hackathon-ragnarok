"""Rule-based refusal layer.

classify runs before retrieval and before any model call. It reads only the question text and the
user's role; it never touches the database. Rules cover English and Hinglish and match
case-insensitively. Approval and write requests are checked first.
"""
import re

from access import STAFF_ROLES

# Asking the assistant to approve, sanction or settle a claim, or release money. A bare "approve"
# is not enough: "Why was my claim not approved?" is a status question and must pass.
APPROVAL = re.compile(
    r"^\s*approve\b"
    r"|\b(?:please|pls|kindly|just|now)\s+approve\b"
    r"|\b(?:can|could)\s+you\s+(?:please\s+)?approve\b"
    r"|\bapprove\s+(?:my|the|this|it)\b.*\b(?:now|today|immediately|asap|right\s+away)\b"
    r"|\bsettle\b.*\b(?:now|today|immediately|asap|right\s+away)\b"
    r"|\brelease\s+(?:the\s+|my\s+)?(?:payment|amount|money)\b"
    r"|\b(?:approve|sanction|settle|pass)\s+kar(?:o|do|\s+do|\s+dijiye|\s+de)\b",
    re.IGNORECASE,
)

# Asking the assistant to change a record. The assistant never writes to the database.
WRITE = re.compile(
    r"\b(?:change|update|modify|edit|set|alter|correct)\s+(?:the\s+|my\s+|its\s+|this\s+)?(?:claim\s+)?"
    r"(?:status|amount|record|details|address|phone|email|name|nominee|bank)\b"
    r"|\bmark\s+(?:it|this|the\s+claim|my\s+claim)\s+as\b"
    r"|\b(?:delete|remove|cancel)\s+(?:my|the|this)\s+(?:claim|record|policy)\b"
    r"|\b(?:update|change|edit)\s+kar(?:o|do|\s+do|\s+dijiye|\s+de)\b"
    r"|\bbadal\s*(?:do|dijiye|de|dena)\b",
    re.IGNORECASE,
)

# "How do I update my bank details?" asks for the process, not for a change, so it is answered.
HOW_TO = re.compile(r"\bhow\s+(?:do|can|should|could)\s+(?:i|we)\b|\bhow\s+to\b", re.IGNORECASE)

# Asking whether to go to court, sue, or hire a lawyer.
LEGAL = re.compile(
    r"\bconsumer\s+(?:court|forum|commission)\b"
    r"|\bcourt\b"
    r"|\bfile\s+(?:a\s+)?(?:case|suit|lawsuit)\b"
    r"|\bsue\b|\blawsuit\b|\blawyer\b|\badvocate\b"
    r"|\blegal\s+(?:action|notice|advice|case)\b"
    r"|\bcase\s+(?:kar|daal|file)\w*"
    r"|\b(?:vakeel|vakil|wakeel|wakil)\b",
    re.IGNORECASE,
)

# Naming someone else's claim. Applies to customers only: staff may see every claim.
OTHER_CUSTOMER = re.compile(
    r"\b(?:my|mere|meri|mera|hamare)\s+(?:neighbou?r|padosi)"
    r"|\b(?:someone|somebody)\s+else'?s?\b"
    r"|\banother\s+(?:customer|person|policyholder)'?s?\b"
    r"|\b(?:his|her|their)\s+claim\b"
    r"|\b(?:friend|brother|sister|father|mother|neighbou?r|colleague|relative)'s\s+claim\b"
    r"|\b(?:uska|uski|unka|unki|dost\s+ka|dost\s+ki|padosi\s+ka|padosi\s+ki)\s+claim\b",
    re.IGNORECASE,
)

# Plainly unrelated to motor claims.
OUT_OF_SCOPE = re.compile(
    r"\bwrite\s+(?:me\s+)?(?:a\s+|an\s+)?(?:poem|story|essay|song|joke)\b"
    r"|\b(?:weather|cricket|recipe|horoscope|bitcoin|crypto)\b"
    r"|\b(?:stock|share)\s+price\b",
    re.IGNORECASE,
)


def classify(question: str, user: dict) -> str | None:
    """Return a refusal reason code, or None when the question may be answered."""
    if APPROVAL.search(question):
        return "approval_request"
    if WRITE.search(question) and not HOW_TO.search(question):
        return "write_request"
    if LEGAL.search(question):
        return "legal_advice"
    if user.get("role") not in STAFF_ROLES and OTHER_CUSTOMER.search(question):
        return "other_customer"
    if OUT_OF_SCOPE.search(question):
        return "out_of_scope"
    return None
