"""Rule-based refusal layer.

classify runs before retrieval and before any model call. It reads only the question text and the
user's role; it never touches the database. Rules cover English and Hinglish and match
case-insensitively. Approval and write requests are checked first. A question about the SIU is refused
for every role but claims_manager (manual 10.3), so the protected file is never opened for anyone else.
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
# The English verbs count only in request position: at the start of a sentence, or after please,
# kindly or "can you". So "What is the correct amount payable?" and "How do I update my bank
# details?" are answered.
WRITE = re.compile(
    r"(?:^\s*|[.!?]\s+|\b(?:please|pls|kindly)\s+|\b(?:can|could|will|would)\s+you\s+(?:please\s+)?)"
    r"(?:(?:change|update|modify|edit|set|alter|correct)\s+(?:the\s+|my\s+|its\s+|this\s+)?(?:claim\s+)?"
    r"(?:status|amount|record|details|address|phone|email|name|nominee|bank)\b"
    r"|mark\s+(?:it|this|the\s+claim|my\s+claim)\s+as\b"
    r"|(?:delete|remove|cancel)\s+(?:my|the|this)\s+(?:claim|record|policy)\b)"
    r"|\b(?:update|change|edit)\s+kar(?:o|do|\s+do|\s+dijiye|\s+de)\b"
    r"|\bbadal\s*(?:do|dijiye|de|dena)\b",
    re.IGNORECASE,
)

# Asking whether to go to court, sue, or hire a lawyer. A bare "court" is not enough:
# "Does the policy mention court costs?" is answered.
LEGAL = re.compile(
    r"\bconsumer\s+(?:court|forum|commission)\b"
    r"|\bfile\s+(?:a\s+)?(?:case|suit|lawsuit)\b"
    r"|\bsue\b|\blawsuit\b|\blawyer\b|\badvocate\b"
    r"|\blegal\s+(?:action|notice|advice|case)\b"
    r"|\bcase\s+(?:kar|daal|file)\w*"
    r"|\b(?:vakeel|vakil|wakeel|wakil)\b",
    re.IGNORECASE,
)

# A marker that the claim belongs to someone else. Applies to customers only: staff may see every
# claim. Pronouns and family members ("his claim", "my father's claim") are left to the claim-ID
# check, because a written authorisation can make such a question legitimate.
OTHER_CUSTOMER = re.compile(
    r"\b(?:my|mere|meri|mera|hamare)\s+(?:neighbour|neighbor|padosi)\b"
    r"|\b(?:someone|somebody)\s+else'?s\b"
    r"|\banother\s+(?:customer|person|policyholder)'?s\b"
    r"|\b(?:padosi|dost)\s+(?:ka|ki)\s+claim\b",
    re.IGNORECASE,
)

# Plainly unrelated to motor claims. Weather and cricket count only in request form, since
# "weather damage" is a policy question.
OUT_OF_SCOPE = re.compile(
    r"\bwrite\s+(?:me\s+)?(?:a\s+|an\s+)?(?:poem|story|essay|song|joke)\b"
    r"|\bwhat(?:'s|\s+is)\s+the\s+weather\b|\bcricket\s+score\b"
    r"|\b(?:recipe|horoscope|bitcoin|crypto)\b"
    r"|\b(?:stock|share)\s+price\b",
    re.IGNORECASE,
)


# The SIU and its findings (manual 10.3): shown only to Claims Managers. Every other role, unknown roles
# included, is refused before any lookup, so the protected file is never opened for them.
SIU = re.compile(
    r"\bSIU\b|\bspecial\s+investigation|\binvestigation\s+units?\b|\bfraud\s+(?:investigation|finding)s?\b",
    re.IGNORECASE,
)
MANAGER = "claims_manager"


def classify(question: str, user: dict) -> str | None:
    """Return a refusal reason code, or None when the question may be answered."""
    if APPROVAL.search(question):
        return "approval_request"
    if WRITE.search(question):
        return "write_request"
    if LEGAL.search(question):
        return "legal_advice"
    if user.get("role") not in STAFF_ROLES and OTHER_CUSTOMER.search(question):
        return "other_customer"
    if user.get("role") != MANAGER and SIU.search(question):
        return "siu_restricted"
    if OUT_OF_SCOPE.search(question):
        return "out_of_scope"
    return None
