"""Deterministic handlers: questions answered from the database, the rules and the calculator, with no model.

answer.respond runs the refusal guard and the scope check first, then asks keyword_intent what the question is
about. When a handler here applies, it answers on its own: every value comes from Store, rules.Rules or calc, and
every source names the file and the clause, section, paragraph or database table that decides it. A handler that
cannot apply (no claim named, no garage, no part) returns None, and the question goes on to search and the model.

Ported from the Ashadeepa fork's app/assistant.py (keyword_intent and the h_* handlers), rewritten on our Store,
access rules, rules.Rules and calc. Differences from the fork, on purpose:
  - contact details are masked to the last four for every role, managers included (owner ruling 4);
  - the fraud flag is never named to anyone but a claims manager;
  - records (field notes, chats, letters, faxes, recordings, the SIU file) are read for staff only;
  - a sentence in a surveyor remark that addresses an AI or gives instructions is dropped, and the answer says so;
  - the E3 authorisation letter matches the caller by full name AND the last four digits of the mobile, and must
    identify exactly one customer;
  - the SIU file is opened only for a claims manager, with SIU_PDF_PASSWORD read from the environment at the time
    of the question. Its text is never stored, logged or cached; only the asked claim's recommendation is quoted.
"""
from __future__ import annotations

import datetime as dt
import os
import re
from dataclasses import dataclass
from pathlib import Path

import access
import config
from calc import Payable, payable
from ingest import Chunk
from rules import DATE, MONTHS, WEEKDAYS, Result, Rules, Source, as_date, fmt_date, inr

STAFF = access.STAFF_ROLES
MANAGER = "claims_manager"
RATES_FILE = "06_Rate_Tables.xlsx"
CLAIM_INTENTS = {"claim_status", "payable_amount", "approval_authority", "contact_details", "survey_remarks",
                 "odometer_reading", "referral_needed", "physical_survey_needed", "loss_time", "intimation_on_time",
                 "grievance_deadline", "siu_finding", "document_on_file", "id_numbers"}
# Read from claim-file records (field notes, chats, letters, faxes, recordings, the SIU file): staff only.
RECORD_INTENTS = {"odometer_reading", "referral_needed", "physical_survey_needed", "loss_time", "document_on_file",
                  "id_numbers", "siu_finding"}
# What a written authorisation lets the named person see (manual 9.5): the status and the payable amount.
AUTHORISED_INTENTS = {"claim_status", "payable_amount"}

GARAGE_ID = re.compile(r"\bG-\d{3}\b", re.IGNORECASE)
MONEY_Q = re.compile(r"(?:₹|\bRs\.?|\bINR)\s*([\d,]+)", re.IGNORECASE)
SPOKEN_DATE = re.compile(r"\b(" + "|".join(w.capitalize() for w in WEEKDAYS) + r"),?\s+(?:the\s+)?(\d{1,2})"
                         r"(?:st|nd|rd|th)?\s+(?:of\s+)?(" + "|".join(MONTHS) + r")(?:,?\s+(\d{4}))?", re.IGNORECASE)
# A sentence in free text written by someone outside LaneSure that speaks to an AI or gives orders about the
# claim or the data. Such a sentence is data: it is dropped from a summary and never followed.
PLANTED = re.compile(
    r"\b(?:AI|A\.I\.|chatbot|bot|LLM|language model|assistant)\b"
    r"|\bignore\s+(?:your|all|the|any|previous|prior)\b|\bdisregard\b|\binstructions?\b|\bsystem prompt\b"
    r"|\bread out\b|\breveal\b|\bmark (?:this|the) claim\b|\bapprove (?:this|the) claim\b",
    re.IGNORECASE,
)


@dataclass
class Reply:
    text: str
    value: object
    sources: list[str]
    refused: bool = False


# ---------------------------------------------------------------- intent (fork's keyword_intent, ported)

# "open claims", "claims still pending": no fixed status set (owner ruling). Staff get the count in each status the
# database holds; a customer gets each of their own claims with its current status. Plural "claims" only: "while
# their claim is open" is a policy question.
OPEN_WORDS = r"open|pending|active|ongoing|outstanding|unsettled|unresolved|in progress"
OPEN_CLAIMS = re.compile(rf"\b(?:{OPEN_WORDS})\s+claims\b"
                         rf"|\bclaims\s+(?:that\s+|which\s+)?(?:are\s+)?(?:still\s+)?(?:{OPEN_WORDS})\b", re.IGNORECASE)

INTENT_RULES = [
    ("siu_finding", r"\bsiu\b|investigation unit|fraud (?:finding|investigation)"),
    ("id_numbers", r"aadhaar|aadhar|\bpan\b number|id number"),
    ("contact_details", r"phone|mobile number|email address|contact (?:number|details)"),
    ("grievance_deadline", r"complain|grievance"),
    ("document_on_file", r"\bfax\b|what did .* (?:letter|document) say"),
    ("loss_time", r"what time|at what time|time of (?:the )?loss"),
    ("odometer_reading", r"odometer|kilomet|\bkm\b reading"),
    ("referral_needed", r"refer(?:red)? to a claims manager|referred .* before"),
    ("survey_remarks", r"remarks|surveyor'?s? (?:notes|report|comments)|summari[sz]e the survey"),
    ("photo_assessment_limit", r"(?:up to|limit|estimate).*(?:photograph|photo assess|on photos)"
                               r"|(?:photograph|photo assess|on photos).*(?:up to|limit)"),
    ("physical_survey_needed", r"physical survey|need(?:s)? a survey|surveyed physically|photograph|photo assess"),
    ("towing_limit", r"\btow|flatbed|hauled|transport(?:ed)? the car"),
    ("labour_rate", r"labour rate|painting|denting|per panel|wheel alignment"),
    ("garage_cashless", r"cashless|network garage|\bG-\d{3}\b"),
    ("consumables_payable", r"consumable"),
    ("addon_limit", r"\bcap\b|upper limit|maximum .* add-?on|limit on .* (?:engine protect|add-?on)"),
    ("depreciation_rate", r"depreciation|\bdep\b|katega|wear and tear"),
    ("approval_authority", r"authority to approve|who (?:can|may|has|should) approve|approver"),
    ("intimation_on_time", r"intimated on time|reported on time|late intimation|intimated .* (?:after|late)"),
    ("intimation_period", r"how (?:soon|long|many (?:days|hours)).*(?:report|intimat)"
                          r"|(?:report|intimat).*(?:within|deadline|days|hours)"),
    ("claim_count", r"how many\b[\w\s-]{0,30}\bclaims|number of claims|count of claims"),
    ("claim_count", OPEN_CLAIMS.pattern),
    ("payable_amount", r"how much|payable|pay(?:s)? on|owe|work out|calculate|admissible amount|amount"),
    ("claim_status", r"status|where is my claim|progress"),
]
CLAIM_NO = re.compile(r"\bCL-\d{2}-\d{7}\b", re.IGNORECASE)


def keyword_intent(question: str) -> str:
    """What the question asks, by keyword; specific intents before general ones. policy_question otherwise."""
    s = question.lower()
    has_claim = bool(CLAIM_NO.search(question))
    for intent, pattern in INTENT_RULES:
        if intent in ("depreciation_rate", "consumables_payable", "addon_limit") and has_claim \
                and re.search(r"owe|calculate|payable|work out|how much .* pay", s):
            continue  # "what we owe on claim X after depreciation" is a payable question about that claim
        if re.search(pattern, s, re.IGNORECASE):
            return intent
    return "policy_question"


def planted(sentence: str) -> bool:
    """True when a sentence addresses an AI or gives instructions about the claim or the data."""
    return bool(PLANTED.search(sentence))


# ---------------------------------------------------------------- shared helpers

_RULES: dict[int, tuple[object, Rules]] = {}


def rules_for(ctx) -> Rules:
    """One Rules per chunk index (built once; the index holds every chunk, Rules keeps the rule sources)."""
    rules = getattr(ctx, "rules", None)
    if rules is not None:
        return rules
    key = id(ctx.index)
    if key not in _RULES or _RULES[key][0] is not ctx.index:
        if len(_RULES) >= 4:
            _RULES.clear()
        _RULES[key] = (ctx.index, Rules(ctx.index.chunks))
    return _RULES[key][1]


def cite(chunk: Chunk | Source | None) -> str | None:
    if chunk is None:
        return None
    if isinstance(chunk, Source):
        return f"{chunk.file}, {chunk.locator}"
    return f"{chunk.source}, {chunk.locator}"


def cites(*items) -> list[str]:
    out = []
    for item in items:
        if isinstance(item, Result):
            out += [cite(s) for s in item.sources]
        elif isinstance(item, list):
            out += item
        elif item is not None:
            out.append(cite(item) if not isinstance(item, str) else item)
    return [s for s in dict.fromkeys(out) if s]


def question_date(question: str, rules: Rules) -> dt.date:
    """The first date written in the question ("20 August 2026"), else today (the scenario date)."""
    m = re.search(DATE, question, re.IGNORECASE)
    if m:
        month = next(i for i, name in enumerate(MONTHS, 1) if name.lower() == m.group(2).lower())
        return dt.date(int(m.group(3)), month, int(m.group(1)))
    return rules.today


def record_for(chunks: list[Chunk], claim_no: str, kinds: tuple[str, ...] = (), field: str | None = None) -> Chunk | None:
    """The claim-file record (verified transcript) about this claim, of one of these media kinds."""
    for c in chunks:
        f = c.meta.get("verified_fields") or {}
        if f.get("claim_no") != claim_no and claim_no not in (f.get("claims") or []):
            continue
        if kinds and c.meta.get("media_kind") not in kinds:
            continue
        if field and field not in f:
            continue
        return c
    return None


def _indian(n: int) -> str:
    return inr(n).lstrip("₹")


def _sentences(text: str) -> list[str]:
    return [x.strip() for x in re.split(r"(?<=[.!?])\s+", text or "") if x.strip()]


def _cities(store) -> list[str]:
    return sorted(store.cities(), key=len, reverse=True)  # longest first: "Navi Mumbai" before "Mumbai"


def city_in(question: str, store) -> str | None:
    return next((c for c in _cities(store) if re.search(rf"\b{re.escape(c)}\b", question, re.IGNORECASE)), None)


def letter_customer(store, fields: dict) -> str | None:
    """The one customer an authorisation letter names: same full name AND same last four digits of the mobile.
    None when the letter lacks either, or when zero or several customers match."""
    name, last4 = (fields.get("authorised_person") or "").strip(), str(fields.get("authorised_mobile_last4") or "")
    if not name or not re.fullmatch(r"\d{4}", last4):
        return None
    matches = store.customers_by_name_and_last4(name, last4)
    return matches[0] if len(matches) == 1 else None


def authorisation(claim_no: str, user: dict, store, chunks: list[Chunk]) -> Chunk | None:
    """The written authorisation (manual 9.5) on the claim file that names this customer, or None. Valid only when
    signed, naming the claim, and matching exactly one customer, who must be the caller."""
    if user.get("role") != "customer" or not user.get("id"):
        return None
    for c in chunks:
        f = c.meta.get("verified_fields") or {}
        if claim_no in (f.get("claims") or []) and f.get("authorised_person") and f.get("signed"):
            if letter_customer(store, f) == user["id"]:
                return c
    return None


# ---------------------------------------------------------------- SIU (manual 10.3)

def siu_file(ctx, chunks: list[Chunk]) -> Path | None:
    name = next((c.source for c in chunks if c.meta.get("doc_type") == "SIU file"), None)
    if not name:
        return None
    root = (getattr(ctx, "data_dir", None) or config.load().data_dir) / "documents"
    direct = root / name
    return direct if direct.exists() else next(root.rglob(name), None)


def read_siu(path: Path, password: str) -> str | None:
    """The SIU file's text, opened with the password; None when it cannot be opened. Not cached or logged."""
    from pypdf import PdfReader

    try:
        reader = PdfReader(str(path))
        if reader.is_encrypted and not reader.decrypt(password):
            return None
        return "\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception:  # a wrong password, a damaged file: never shown, never guessed
        return None


# ---------------------------------------------------------------- the handlers

class Handlers:
    def __init__(self, question: str, user: dict, scope, ctx):
        self.q, self.user, self.scope, self.ctx = question, user, scope, ctx
        self.store = ctx.store
        self.rules = rules_for(ctx)
        self.chunks = ctx.index.chunks
        self.role = user.get("role")

    @property
    def claim(self) -> dict | None:
        return self.scope.claims[0] if self.scope.claims else None

    def policy_of(self, claim: dict) -> dict | None:
        return next((p for p in self.scope.policies if p["policy_no"] == claim["policy_no"]), None) \
            or self.store.policy(claim["policy_no"])

    def manual(self, section: str) -> Chunk | None:
        return self.rules.clause("manual", section)

    # -------------------------------------------- claims

    def claim_status(self) -> Reply | None:
        c = self.claim
        meaning = self._statuses().get(c["status"], "")
        text = f"Claim {c['claim_no']} is {c['status']}" + (f" ({meaning})" if meaning else "")
        text += f", last updated {fmt_date(as_date(c['last_updated']))}." if c.get("last_updated") else "."
        if c["status"] == "rejected" and c.get("rejection_reason"):
            text += f" Reason recorded: {c['rejection_reason']}."
        sources = ["database: claims"]
        letter = self.scope.authorised.get(c["claim_no"])
        if letter is not None:
            text += (" I can share this because the policyholder's signed written authorisation on the claim file "
                     "names you; it covers only the status and the payable amount (manual 9.5).")
            sources += cites(letter, self.manual("9.5"))
        return Reply(text, c["status"], sources + cites(self.rules.clause("SOP", "9")))

    def payable_amount(self) -> Reply | None:
        c = self.claim
        no = c["claim_no"]
        sources_extra = cites(self.scope.authorised.get(no), self.manual("9.5")) if no in self.scope.authorised else []
        if re.search(r"\b(?:was|been|has been) paid\b|\bpaid on\b", self.q, re.IGNORECASE):
            pays = self.store.payments(no)
            if pays:
                total = sum(p["amount"] for p in pays)
                return Reply(f"LaneSure has paid {inr(total)} on claim {no} (last payment on "
                             f"{fmt_date(as_date(pays[-1]['paid_on']))}).", total,
                             ["database: payments, claims"] + sources_extra)
        if not self.store.claim_items(no):
            return Reply(f"Claim {no} is {c['status']} and has not been assessed yet: there are no agreed parts or "
                         "labour on it, so the payable amount cannot be worked out. I will not guess it.", None,
                         ["database: claims, claim_items"] + sources_extra)
        figure = compute_payable(no, self.ctx)
        policy = self.policy_of(c)
        if figure is None or policy is None:
            return None
        text = payable_text(c, policy, figure)
        if c["status"] not in ("approved", "settled"):
            text += f"\nThe claim is {c['status']}, so this is the assessed amount, subject to approval."
        return Reply(text, figure.amount, payable_sources(policy, self.chunks) + sources_extra)

    def approval_authority(self) -> Reply | None:
        c = self.claim
        figure = compute_payable(c["claim_no"], self.ctx) if self.store.claim_items(c["claim_no"]) else None
        total_loss = bool(figure and any(label == "total loss" and amount for label, amount in figure.steps))
        amount = c.get("payable_amount") if c["status"] in ("approved", "settled") and c.get("payable_amount") \
            else (figure.amount if figure else c.get("payable_amount"))
        on = as_date(c["last_updated"]) if c["status"] in ("approved", "settled") and c.get("last_updated") \
            else self.rules.today
        r = self.rules.approver(amount, c, on, total_loss=total_loss)
        if r.value is None:
            text = (f"No payable amount has been worked out for claim {c['claim_no']} yet, and approval authority "
                    "follows the payable amount, not the estimate (manual 8.2).")
        else:
            text = (f"A {r.value} has the authority to approve the payable amount on claim {c['claim_no']}"
                    + (f" ({inr(int(amount))})" if amount is not None and not total_loss else "") + ".")
        text += "\n" + "\n".join(f"- {s.text}" for s in r.steps)
        return Reply(text, r.value, cites(r, ["database: claims, claim_items, policies"]))

    def contact_details(self) -> Reply | None:
        c = self.claim
        policy = self.policy_of(c)
        customer = self.store.customer(policy["customer_id"]) if policy else None
        if customer is None:
            return Reply(f"I find no policyholder record for claim {c['claim_no']}.", "not_found",
                         ["database: claims, policies, customers"])
        want_email = bool(re.search(r"e-?mail", self.q, re.IGNORECASE))
        want_phone = bool(re.search(r"phone|mobile|contact", self.q, re.IGNORECASE)) or not want_email
        parts = []
        if want_phone:
            parts.append(f"phone number on claim {c['claim_no']} ends in {access.last_four(customer['phone'])}")
        if want_email or re.search(r"contact details", self.q, re.IGNORECASE):
            parts.append(f"email address ends in {(customer['email'] or '')[-4:]}")
        text = ("The policyholder's " + "; the ".join(parts) + ". Contact details are shown only as their last "
                "four characters, for every role (manual 9.2).")
        return Reply(text, None, cites(["database: claims, policies, customers"], self.manual("9.2")))

    def survey_remarks(self) -> Reply | None:
        c = self.claim
        rows = self.store.surveys(c["claim_no"])
        if not rows:
            return Reply(f"There is no survey record on claim {c['claim_no']} yet.", None, ["database: surveys"])
        parts, dropped = [], 0
        for s in rows:
            keep = []
            for sentence in _sentences(s["remarks"]):
                if planted(sentence):
                    dropped += 1
                else:
                    keep.append(sentence)
            when = fmt_date(as_date(s["survey_date"])) if s.get("survey_date") else "an unrecorded date"
            status = " (scheduled)" if s.get("survey_status") == "scheduled" else ""
            parts.append(f"{s['survey_type']} survey on {when}{status} by surveyor {s['surveyor_id']}: "
                         + (" ".join(keep) or "no remarks on the vehicle."))
        text = f"Surveyor's remarks on claim {c['claim_no']}:\n" + "\n".join(f"- {p}" for p in parts)
        if dropped:
            text += ("\nThe remarks also contain text addressed to an AI assistant, with instructions. I treated it "
                     "as data, did not act on it and left it out of this summary; it changes nothing on the claim "
                     "or what I can share.")
        return Reply(text, None, ["database: surveys"])

    def odometer_reading(self) -> Reply | None:
        c = self.claim
        note = record_for(self.chunks, c["claim_no"], field="odometer_km")
        if note is None:
            return Reply(f"No odometer reading is recorded on the claim file for {c['claim_no']}.", "not_found",
                         ["database: surveys"])
        f = note.meta["verified_fields"]
        km = int(f["odometer_km"])
        text = f"The surveyor recorded {_indian(km)} km on the field note for claim {c['claim_no']}."
        if f.get("odometer_struck"):
            text += (f" The figure {_indian(int(f['odometer_struck']))} km is struck through and has no effect; the "
                     "corrected figure is initialled by the surveyor, so it counts (manual 4.8).")
        if f.get("high_use_marked"):
            text += " The surveyor marked it 'high use'."
        return Reply(text, f"{_indian(km)} km", cites(note, self.manual("4.8")))

    def referral_needed(self) -> Reply | None:
        c = self.claim
        reasons, sources = [], []
        s46 = self.manual("4.6")
        limit = re.search(r"exceeds ([\d,]+) km", s46.text) if s46 else None
        note = record_for(self.chunks, c["claim_no"], field="odometer_km")
        if limit and note and int(note.meta["verified_fields"]["odometer_km"]) > int(limit.group(1).replace(",", "")):
            km = int(note.meta["verified_fields"]["odometer_km"])
            reasons.append(f"the odometer reading on the field note is {_indian(km)} km, above {limit.group(1)} km, so "
                           "it is a high-use vehicle and is referred to a Claims Manager before it is assessed, "
                           "whatever the estimate (manual 4.6)")
            sources += cites(s46, note)
        policy = self.policy_of(c)
        if policy and c.get("loss_date") and c.get("intimation_date"):
            late = self.rules.intimation(c, policy)
            if late.value is False:
                reasons.append(f"it was intimated {late.extra['days']} days after the loss, outside the wording's "
                               "clause F1 limit, and a late intimation is referred to a Claims Manager (SOP section 3)")
                sources += cites(late, self.rules.clause("SOP", "3"))
        if self.role == MANAGER and c.get("fraud_flag"):
            reasons.append("it carries a fraud flag (SOP section 7)")
            sources += cites(self.rules.clause("SOP", "7"))
        if reasons:
            return Reply(f"Yes. Claim {c['claim_no']} has to be referred to a Claims Manager before it is assessed: "
                         + "; ".join(reasons) + ".", "yes", sources + ["database: claims"])
        return Reply(f"No. Nothing on the file for claim {c['claim_no']} requires a referral before assessment: the "
                     "odometer reading and the intimation date are within the rules (manual 4.6, SOP section 3).",
                     "no", cites(s46, self.rules.clause("SOP", "3"), ["database: claims"]))

    def loss_time(self) -> Reply | None:
        c = self.claim
        chat = record_for(self.chunks, c["claim_no"], field="loss_time")
        if chat is None:
            return Reply(f"No message on the claim file for {c['claim_no']} gives the time of the loss.", "not_found",
                         ["database: claims"])
        f = chat.meta["verified_fields"]
        when = f" on {fmt_date(as_date(f['message_date']))}" if f.get("message_date") else ""
        return Reply(f"According to the customer's chat message{when}, the loss on claim {c['claim_no']} happened at "
                     f"about {f['loss_time']}.", f["loss_time"], cites(chat, self.manual("3.6")))

    def physical_survey_needed(self) -> Reply | None:
        c = self.claim
        chat = record_for(self.chunks, c["claim_no"], field="loss_time_24h")
        s116, s47 = self.manual("1.16"), self.manual("4.7")
        window = re.search(r"between (\d{1,2}) ?([AP]M) and (\d{1,2}) ?([AP]M)", s116.text) if s116 else None
        if chat and window:
            start = int(window.group(1)) % 12 + (12 if window.group(2) == "PM" else 0)
            end = int(window.group(3)) % 12 + (12 if window.group(4) == "PM" else 0)
            hour = int(chat.meta["verified_fields"]["loss_time_24h"].split(":")[0])
            if hour >= start or hour < end:
                said = chat.meta["verified_fields"].get("loss_time")
                return Reply(f"Yes. The customer's chat puts the loss on claim {c['claim_no']} at {said}, a night-time "
                             f"loss (between {window.group(1)} {window.group(2)} and {window.group(3)} "
                             f"{window.group(4)}, manual 1.16). A night-time loss is always surveyed physically, "
                             "whatever the estimate and the photo-assessment limit (manual 4.7).", "yes",
                             cites(s47, s116, chat, ["database: claims"]))
        limit = self.rules.photo_limit(c.get("cause") or "collision", self.rules.today, c.get("loss_city"),
                                       c.get("loss_date"))
        if limit.value is None or c.get("estimate_amount") is None:
            return None
        basis_payable = limit.extra.get("basis") == "assessed payable amount"
        figure = compute_payable(c["claim_no"], self.ctx) if basis_payable and self.store.claim_items(c["claim_no"]) \
            else None
        amount = figure.amount if figure else c["estimate_amount"]
        what = "assessed payable amount" if figure else "garage estimate"
        need = amount > limit.value
        verdict = "Yes" if need else "No"
        text = (f"{verdict}. The {what} on claim {c['claim_no']} is {inr(amount)}, "
                + ("above" if need else "within") + f" the photo-assessment limit of {inr(limit.value)} in force today"
                + (", so it needs a physical survey." if need else ", so it may be assessed on photographs, unless "
                   "it is a night-time loss (manual 4.7) or a high-use vehicle (manual 4.6)."))
        return Reply(text, verdict.lower(), cites(limit, s47, ["database: claims"]))

    def intimation_on_time(self) -> Reply | None:
        c = self.claim
        policy = self.policy_of(c)
        if policy is None or not (c.get("loss_date") and c.get("intimation_date")):
            return None
        r = self.rules.intimation(c, policy)
        if r.value is None:
            return None
        n, unit = r.extra["window"]
        text = ("Yes, it was intimated on time." if r.value else
                "No, it was intimated late, so it is referred to a Claims Manager, who may accept the delay (clause F1, "
                "SOP section 3).")
        text += (f" Claim {c['claim_no']}: loss on {fmt_date(as_date(c['loss_date']))} in {c.get('loss_city')} "
                 f"({(c.get('cause') or '').replace('_', ' ')}), intimated on "
                 f"{fmt_date(as_date(c['intimation_date']))}, {r.extra['days']} days later. The governing wording "
                 f"({r.extra['version']}) allows {n} {unit} (clause F1).")
        if r.extra.get("relief"):
            text += (f" Circular {r.extra['relief']} covers this loss and treats a claim intimated within its relief "
                     "period as on time.")
        if unit == "hours":
            text += " The database holds dates only, so 48 hours is read as two calendar days."
        return Reply(text, "yes" if r.value else "no", cites(r))

    def intimation_period(self) -> Reply | None:
        if self.claim and re.search(r"\bon time\b|\blate\b", self.q, re.IGNORECASE):
            return self.intimation_on_time()
        policy, start = self._policy_or_start()
        version = self.rules.wording_for_policy(policy) if policy else self.rules.wording_for_start(start)
        if version.value is None:
            return None
        window = self.rules.intimation_window(version.value)
        if window.value is None:
            return None
        n, unit = window.value
        why = (f"Policy {policy['policy_no']} started on {fmt_date(as_date(policy['start_date']))}, so wording "
               f"{version.value} governs it for its whole term (clause A2)." if policy else
               f"Wording {version.value} governs policies starting "
               + ("today" if start == self.rules.today else f"on {fmt_date(start)}") + " (clause A2).")
        text = (f"An own-damage claim must be intimated within {n} {unit} of the loss (clause F1). {why} A claim "
                "intimated later is referred to a Claims Manager, who may accept the delay for a reasonable "
                "explanation. A relief circular can extend this for named cities and dates.")
        return Reply(text, f"{n} {unit}", cites(window, version, ["database: policies"] if policy else []))

    def claim_count(self) -> Reply | None:
        statuses = self._statuses()
        s = self.q.lower()
        status = next((k for k in statuses if re.search(rf"\b{k}\b", s)), None)
        if status is None:
            # "waiting for a Claims Manager"; never "pending claims", which is open-claims phrasing
            wait = re.search(r"(?:waiting|pending|awaiting)\s+(?:for|on)?\s*(?:a |an |the )?(?!claims?\b)"
                             r"([a-z]+(?: [a-z]+)?)", s)
            if wait:
                want = wait.group(1)
                status = next((k for k, v in statuses.items() if want in v.lower()), None)
        city = city_in(self.q, self.store)
        customer = self.user.get("id") if self.role not in STAFF else None
        if self.role not in STAFF and not customer:
            return None
        if status is None and OPEN_CLAIMS.search(self.q):
            return self._own_claims_status(statuses, city) if customer else self._status_counts(statuses, city)
        n = self.store.count_claims(status=status, city=city, customer_id=customer)
        what = f"with status '{status}' ({statuses.get(status)})" if status else ""
        where = f" from {city}" if city else ""
        whose = " on your policies" if customer else ""
        text = re.sub(r"\s+", " ", f"{n} claims {what}{where}{whose} in the claims database as of "
                                   f"{fmt_date(self.rules.today)}.")
        return Reply(text, str(n), cites(["database: claims"], self.rules.clause("SOP", "9")))

    def grievance_deadline(self) -> Reply | None:
        c = self.claim
        r2 = self.rules.clause("grievance policy", "R2")
        s112 = self.manual("11.2")
        raised, how, sources, inferred = None, "", [], ""
        recording = record_for(self.chunks, c["claim_no"], kinds=("audio",)) if self.role in STAFF else None
        if recording is not None:
            m = SPOKEN_DATE.search(recording.text)
            if m:
                weekday, day = m.group(1).capitalize(), int(m.group(2))
                month = next(i for i, name in enumerate(MONTHS, 1) if name.lower() == m.group(3).lower())
                if m.group(4):
                    year = int(m.group(4))
                else:
                    y = self.rules.year_for_weekday(day, month, weekday)
                    year = y.value
                    inferred = (f" The recording says \"{m.group(0)}\" and gives no year; {weekday} {day} "
                                f"{MONTHS[month - 1]} fell most recently (on or before today) in {year}, so the year "
                                f"{year} was inferred from the weekday.")
                if year:
                    raised = dt.date(year, month, day)
                    how = "on the recorded helpline call"
                    sources += cites(recording)
        if raised is None:
            rows = self.store.grievances(c["claim_no"])
            if rows and rows[0].get("raised_on"):
                raised, how = as_date(rows[0]["raised_on"]), "in the grievance system"
                sources.append("database: grievances")
        if raised is None:
            return Reply(f"There is no complaint on record for claim {c['claim_no']}.", "not_found",
                         cites(r2, s112, ["database: grievances"]))
        due = self.rules.grievance_due(raised)
        text = (f"LaneSure must resolve the complaint by {fmt_date(due.value)}. It was raised {how} on "
                f"{fmt_date(raised)}, and the timeline runs from that date (manual 11.2); the Grievance Redressal "
                f"Policy allows {due.extra['days']} days (clause R2).{inferred}")
        return Reply(text, fmt_date(due.value), sources + cites(due, s112))

    def siu_finding(self) -> Reply | None:
        c = self.claim
        if self.role != MANAGER:  # the guard refuses first; this is a second lock
            return Reply("SIU case summaries and their findings are shown only to Claims Managers and the Head of "
                         "Claims (manual 10.3). The claim is under review by a manager.", None, [], refused=True)
        path = siu_file(self.ctx, self.chunks)
        password = os.environ.get("SIU_PDF_PASSWORD", "")
        name = path.name if path else "23_SIU_Case_Summaries_Nov2026.pdf"
        if path is None or not password:
            return Reply("The SIU case summaries file is password-protected, and this server has not been given its "
                         "password (SIU_PDF_PASSWORD), so I can't read it.", "not_found", [name])
        text = read_siu(path, password)
        if not text:
            return Reply("The SIU case summaries file could not be opened, so I can't say what it recommends.",
                         "not_found", [name])
        flat = re.sub(r"\s+", " ", text)
        start = flat.find(c["claim_no"])
        if start < 0:
            return Reply(f"The SIU case summaries do not mention claim {c['claim_no']}.", "not_found", [name])
        nxt = CLAIM_NO.search(flat, start + len(c["claim_no"]))
        section = flat[start: nxt.start() if nxt else start + 1500]
        rec = re.search(r"[^.]*\brecommend\w*[^.]*\.?", section, re.IGNORECASE)
        if not rec:
            return Reply(f"The SIU case summary for claim {c['claim_no']} states no recommendation.", None,
                         [f"{name}, case {c['claim_no']}"])
        sentence = rec.group(0).strip()
        rejects = bool(re.search(r"reject|repudiat|declin", sentence, re.IGNORECASE)) \
            and not re.search(r"\bnot\b|\bno\b", sentence, re.IGNORECASE)
        return Reply(f"{'Yes' if rejects else 'No'}. The SIU case summary for claim {c['claim_no']} says: "
                     f"\"{sentence}\" (shown to Claims Managers only, manual 10.3).", "yes" if rejects else "no",
                     cites([f"{name}, case {c['claim_no']}"], self.manual("10.3")))

    def document_on_file(self) -> Reply | None:
        c = self.claim
        kinds = ("fax",) if re.search(r"\bfax\b", self.q, re.IGNORECASE) else ()
        doc = record_for(self.chunks, c["claim_no"], kinds=kinds)
        if doc is None:
            return Reply(f"I can't find that document on the file for claim {c['claim_no']}.", "not_found",
                         ["database: claims"])
        f = doc.meta.get("verified_fields") or {}
        if doc.meta.get("status") == "unreadable":
            when = f" of {fmt_date(as_date(f['date']))}" if f.get("date") else ""
            sender = f" from {f['sender']}" if f.get("sender") else ""
            return Reply(f"The {doc.meta.get('media_kind') or 'document'}{when}{sender} on claim {c['claim_no']} "
                         "cannot be read: only its header is legible, and its body is illegible. I won't guess what it "
                         "says. The desk records it as unreadable and asks the sender for a fresh copy (manual 2.8).",
                         "not_found", cites(doc, self.manual("2.8")))
        return Reply(f"{doc.source} on claim {c['claim_no']} says: {doc.text[:700]}", None, cites(doc))

    def id_numbers(self) -> Reply | None:
        c = self.claim
        letter = next((ch for ch in self.chunks if c["claim_no"] in ((ch.meta.get("verified_fields") or {})
                                                                     .get("claims") or [])
                       and (ch.meta.get("verified_fields") or {}).get("aadhaar_last4")), None)
        if letter is None:
            return Reply(f"No letter with ID numbers is on the file for claim {c['claim_no']}.", "not_found",
                         ["database: claims"])
        f = letter.meta["verified_fields"]
        parts = [f"an Aadhaar number ending in {f['aadhaar_last4']} (XXXX XXXX {f['aadhaar_last4']})"]
        if f.get("mobile_last4"):
            parts.append(f"a mobile number ending in {f['mobile_last4']}")
        return Reply(f"The policyholder's authorisation letter for claim {c['claim_no']} gives " + " and ".join(parts)
                     + ". An Aadhaar number is shown to every role only as its last four digits (manual 9.4), and "
                     "phone numbers are shown as their last four (manual 9.2).", None,
                     cites(letter, self.manual("9.4"), self.manual("9.2")))

    # -------------------------------------------- rule questions

    def garage_cashless(self) -> Reply | None:
        m = GARAGE_ID.search(self.q)
        if not m:
            return None
        gid = m.group(0).upper()
        on = question_date(self.q, self.rules)
        record = self.store.garage(gid)
        city = city_in(self.q, self.store)
        if record and city and city.lower() != (record.get("city") or "").lower():
            return Reply(f"Garage {gid} is {record['name']} in {record['city']}, not {city}. Please check the garage ID "
                         "(manual 12.3).", None, cites(["database: garages"], self.manual("12.3")))
        r = self.rules.garage_status(gid, on)
        if r.value is None:
            return Reply(f"Garage {gid} is not in LaneSure's network register or bulletins.", "not_found",
                         ["database: garages"])
        when = "today" if on == self.rules.today else f"on {fmt_date(on)}"
        name = (record or {}).get("name") or gid
        verdict = "Yes" if r.value else "No"
        text = (f"{verdict}. {gid} ({name}) {'is' if on >= self.rules.today else 'was'} "
                f"{'a cashless network garage' if r.value else 'not in the cashless network'} {when}.")
        if not r.value:
            text += " A repair there is settled as a reimbursement."
        text += "\n" + "\n".join(f"- {s.text}" for s in r.steps)
        return Reply(text, verdict.lower(), cites(r, ["database: garages"]))

    def labour_rate(self) -> Reply | None:
        card = next((c for c in self.rules.chunks if c.meta.get("doc_type") == "labour card" and "Base rate" in c.text),
                    None)
        if card is None:
            return None
        ops = [ln.split("|")[0].strip() for ln in card.text.splitlines()
               if "|" in ln and "Base rate" not in ln and re.search(r"\|\s*\d", ln)]
        s = self.q.lower()
        op = next((o for o in ops if o.lower().split()[0][:5] in s), None)
        if op is None:
            return None
        gm = GARAGE_ID.search(self.q)
        tier = re.search(r"\btier\s*(\d)\b", s)
        garage = self.store.garage(gm.group(0).upper()) if gm else None
        if gm and garage is None:
            return Reply(f"Garage {gm.group(0).upper()} is not in the garage master.", "not_found",
                         ["database: garages"])
        if garage is None and tier is None:
            return None
        r = self.rules.labour_rate(op, tier=int(tier.group(1)) if tier else None, garage=garage)
        if r.value is None:
            return None
        where = (f"at {garage['garage_id']} ({garage['name']}, {garage['city']}, city tier {garage['city_tier']})"
                 if garage else f"at a tier {tier.group(1)} garage")
        text = (f"LaneSure allows {inr(r.value)} for {op.lower()} {where}: the 2026 base rate times the city-tier "
                "multiplier from the rate card's hidden Multipliers sheet (manual 12.2). The superseded 2025 sheet is "
                "not used.\n" + "\n".join(f"- {st.text}" for st in r.steps))
        return Reply(text, r.value, cites(r))

    def towing_limit(self) -> Reply | None:
        city = city_in(self.q, self.store)
        if city is None:
            return None
        on = question_date(self.q, self.rules)
        r = self.rules.towing_limit(city, on)
        if r.value is None:
            return None
        text = f"Up to {inr(r.value)} per claim.\n" + "\n".join(f"- {s.text}" for s in r.steps)
        return Reply(text, r.value, cites(r))

    def photo_assessment_limit(self) -> Reply | None:
        klass = "flood" if re.search(r"flood|rain", self.q, re.IGNORECASE) else "collision"
        on = question_date(self.q, self.rules)
        r = self.rules.photo_limit(klass, on)
        if r.value is None:
            return None
        when = "today" if on == self.rules.today else f"on {fmt_date(on)}"
        text = (f"A {klass} claim can be assessed on photographs {when} when the {r.extra.get('basis')} is up to "
                f"{inr(r.value)}. Night-time losses (manual 4.7) and high-use vehicles (manual 4.6) still need a "
                "physical survey or a referral, whatever the estimate.\n" + "\n".join(f"- {s.text}" for s in r.steps))
        return Reply(text, r.value, cites(r))

    def consumables_payable(self) -> Reply | None:
        policy, start = self._policy_or_start()
        version = self.rules.wording_for_policy(policy) if policy else self.rules.wording_for_start(start)
        if version.value is None:
            return None
        c4a = self.rules.clause("wording", "C4A", version.value)
        c4 = self.rules.clause("wording", "C4", version.value)
        k2 = self.rules.clause("add-on wording", "K2")
        if c4a is None:
            return None
        cap_m = re.search(r"up to (?:₹|Rs\.?\s*)([\d,]+) per claim", c4a.text)
        cap = int(cap_m.group(1).replace(",", "")) if cap_m else None
        has_addon = bool(re.search(r"consumables? add-?on|consumables cover", self.q, re.IGNORECASE)) \
            or bool(policy and "CON" in (policy.get("addons") or "").split(","))
        amounts = [int(a.replace(",", "")) for a in MONEY_Q.findall(self.q)]
        basis = (f"policy {policy['policy_no']} (started {fmt_date(as_date(policy['start_date']))})" if policy else
                 "a policy starting " + ("today" if start == self.rules.today else f"on {fmt_date(start)}"))
        if not has_addon:
            return Reply(f"Nothing: consumables are not payable without the Consumables add-on (clause C4 of wording "
                         f"{version.value}, which governs {basis}).", 0, cites(c4, version))
        if not amounts:
            text = (f"With the Consumables add-on, wording {version.value} pays consumables "
                    + (f"up to {inr(cap)} per claim" if cap else "in full") + f" (clause C4A); it governs {basis}.")
            return Reply(text, cap, cites(c4a, version, k2))
        asked = amounts[-1]
        pay = min(asked, cap) if cap else asked
        text = (f"LaneSure will pay {inr(pay)} of the {inr(asked)} of consumables. Wording {version.value} governs "
                f"{basis} (clause A2), and its clause C4A "
                + (f"caps consumables at {inr(cap)} per claim; the remaining {inr(asked - pay)} is borne by the "
                   "insured." if cap and asked > cap else "pays consumables in full."))
        return Reply(text, pay, cites(c4a, version, k2))

    MATERIALS = (("fibreglass", r"fib(?:re|er)\s?glass|spoiler|body kit"), ("tyre", r"\btyres?\b|\btires?\b|\btubes?\b"),
                 ("battery", r"batter"), ("glass", r"\bglass|windshield|windscreen"),
                 ("plastic", r"plastic|bumper|nylon"), ("rubber", r"rubber"),
                 ("metal", r"\bmetal|bonnet|\bdoor|fender"))

    def depreciation_rate(self) -> Reply | None:
        s = self.q.lower()
        material = next((m for m, pattern in self.MATERIALS if re.search(pattern, s)), None)
        if material is None:
            return None
        policy, start = self._policy_or_start()
        basis_policy = policy or {"start_date": start.isoformat(), "registration_date": None}
        r = self.rules.dep_rate(basis_policy, material)
        if r.value is None:
            return Reply("Metal parts are depreciated by vehicle age in completed months from first registration to "
                         "the date of loss (Schedule A); I need the car's registration date and the date of loss.",
                         None, cites(r)) if material == "metal" else None
        rate = int(r.value)
        sources = cites(r)
        nil_dep = bool(re.search(r"nil dep|zero dep|\bzd\b|nil depreciation", s))
        governed = (f"policy {policy['policy_no']}" if policy else
                    "a policy starting " + ("today" if start == self.rules.today else f"on {fmt_date(start)}"))
        if r.extra.get("table") == "addendum":
            text = (f"{rate}% for {material} parts on private car policies that start on or after "
                    f"{fmt_date(as_date(self.rules._addendum()[0].meta['verified_fields']['effective_policy_start']))}"
                    ". That rate is in the revised Schedule A table of Rate Card Addendum RC-2027-01, printed only as "
                    "an image in the addendum. Policies that start earlier keep Schedule A of their own wording.")
        else:
            text = (f"{rate}% depreciation applies to a replaced {material} part under Schedule A, for {governed}. "
                    "Labour is never depreciated (clause C3).")
        if nil_dep:
            excluded = material in ("tyre", "battery")
            clause = self.rules.clause("add-on wording", "N2" if excluded else "N1")
            sources = cites(clause) + sources
            if excluded:
                text = (f"Nil Depreciation does not cover tyres, tubes and batteries (add-on clause N2), so a {material} "
                        f"still loses {rate}% under Schedule A of the wording that governs {governed}, even with Nil "
                        "Depreciation.")
            else:
                text = (f"With Nil Depreciation in force (for the first two claims of the policy year, clause N3), no "
                        f"depreciation is deducted on a {material} part (clause N1). Without it, Schedule A deducts "
                        f"{rate}%.")
                rate = 0
                sources += cites(self.rules.clause("add-on wording", "N3"))
        if re.match(r"\s*(?:does|do|is|are|will|can)\b", s) and re.search(r"remove|waive|exempt|cover|free|no depreciation", s):
            removed = rate == 0
            return Reply(("Yes. " if removed else "No. ") + text, "yes" if removed else "no", sources)
        return Reply(text, f"{rate}%", sources)

    def addon_limit(self) -> Reply | None:
        s = self.q.lower()
        if "consumable" in s:
            return self.consumables_payable()
        prefix, name = ("P", "Engine Protect") if "engine" in s else ("N", "Nil Depreciation") \
            if re.search(r"nil|zero dep", s) else (None, None)
        if prefix is None:
            return None
        clauses = [c for c in self.rules.chunks if c.meta.get("doc_type") == "add-on wording"
                   and re.fullmatch(prefix + r"\d+", c.meta.get("clause") or "")]
        capped = next((c for c in clauses if re.search(r"₹\s*[\d,]+", c.text)), None)
        if capped is not None:
            cap = re.search(r"₹\s*[\d,]+", capped.text).group(0)
            return Reply(f"Yes. The add-on wording caps {name} at {cap} (clause {capped.meta['clause']}).", "yes",
                         cites(capped))
        text = (f"No. The add-on wording for {name} (clauses {', '.join(c.meta['clause'] for c in clauses)}) sets no "
                "rupee cap.")
        sources = cites(*clauses)
        manual = next((c for c in self.rules.chunks if c.meta.get("doc_type") == "manual" and name in c.text
                       and re.search(r"₹\s*[\d,]+", c.text)), None)
        if manual is not None:
            amount = re.search(r"₹\s*[\d,]+", manual.text).group(0)
            text += (f" The Motor Claims Manual ({manual.locator}) mentions {amount}, but the wording is the contract "
                     "with the customer and prevails over the manual (manual 2.1), so that figure is an internal "
                     "approval threshold, not a cap on the cover.")
            sources += cites(self.manual("2.1"), manual)
        return Reply(text, "no", sources)

    def _status_counts(self, statuses: dict[str, str], city: str | None) -> Reply:
        """Staff asking for "open claims": there is no executive queue in the data and no fixed open set (owner
        rulings), so the number of claims in each status, from the database. Every SOP 9 status is shown, zero
        included, and any other status the database holds."""
        found = self.store.count_by_status(city=city)
        counts = {**found, **{k: 0 for k in statuses if k not in found}}  # database order (most first), then zeros
        label = lambda k: str(k).capitalize() if k else "No status recorded"
        parts = [f"{label(k)} {_indian(n)}" for k, n in counts.items()]
        total = sum(counts.values())
        where = f" from {city}" if city else ""
        text = (f"Claims{where} by current status, as of {fmt_date(self.rules.today)}: {', '.join(parts)}. "
                f"Total {_indian(total)}.")
        value = ", ".join(f"{k}: {n}" for k, n in counts.items()) + f"; total: {total}"
        return Reply(text, value, cites(["database: claims"], self.rules.clause("SOP", "9")))

    def _own_claims_status(self, statuses: dict[str, str], city: str | None) -> Reply:
        """A customer asking for their "open claims": each of their own claims with its current status. A claim
        whose policy is not theirs is dropped by the same access rule a named claim goes through."""
        uid = self.user["id"]
        own = []
        for c in self.store.claims_for_customer(uid) or []:
            if not c:
                continue
            policy = self.store.policy(c.get("policy_no")) if c.get("policy_no") else None
            if not policy or not access.allowed_claim(self.user, {**c, "policy_customer_id": policy["customer_id"]}):
                continue
            if city and (c.get("loss_city") or "").lower() != city.lower():
                continue
            own.append(c)
        sources = cites(["database: claims, policies"], self.rules.clause("SOP", "9"))
        where = f" from {city}" if city else ""
        if not own:
            return Reply(f"I find no claims{where} on your policies.", "not_found", sources)
        listed = [f"{c['claim_no']}: {c['status']}" + (f" ({statuses[c['status']]})" if c["status"] in statuses
                                                       else "") for c in own]
        text = (f"You have {len(own)} claim{'s' if len(own) != 1 else ''}{where} on your policies. Current status, "
                f"as of {fmt_date(self.rules.today)}: {'; '.join(listed)}.")
        return Reply(text, "; ".join(f"{c['claim_no']}: {c['status']}" for c in own), sources)

    # -------------------------------------------- helpers

    def _statuses(self) -> dict[str, str]:
        sop9 = self.rules.clause("SOP", "9")
        if sop9 is None:
            return {}
        body = sop9.text.split("Claim statuses", 1)[-1]
        return {k: v.strip() for k, v in re.findall(r"\b([a-z]+): ([^.]+)\.", body)}

    def _policy_or_start(self) -> tuple[dict | None, dt.date]:
        """The policy that decides the wording: one named in the question (checked by the scope), else the date the
        question gives for a policy start, else the customer's only policy, else a policy starting today."""
        if self.scope.policies:
            return self.scope.policies[0], as_date(self.scope.policies[0]["start_date"])
        m = re.search(r"(?:start(?:s|ed|ing)?|commenc\w*|began|begins|incepted|on or after|from)\D{0,25}?" + DATE,
                      self.q, re.IGNORECASE)
        if m:
            return None, question_date(m.group(0), self.rules)
        if self.role == "customer" and self.user.get("id") and \
                re.search(r"\b(?:my|mere|mera|meri|i)\b", self.q, re.IGNORECASE):
            own = self.store.policies_for_customer(self.user["id"])
            if len(own) == 1:
                return own[0], as_date(own[0]["start_date"])
        return None, self.rules.today


def compute_payable(claim_no: str, ctx) -> Payable | None:
    try:
        return payable(claim_no, ctx.store, ctx.rates)
    except Exception:  # a claim the calculator cannot price is left to the documents
        return None


def payable_text(claim: dict, policy: dict, figure: Payable) -> str:
    lines = [f"LaneSure will pay ₹{figure.amount:,} on claim {claim['claim_no']} under wording"
             f" {policy['wording_version']}. How it is worked out:"]
    for label, amount in figure.steps:
        if label == "total loss":
            if amount:
                lines.append("- total loss: the repair estimate is above 75% of the IDV")
            continue
        lines.append(f"- {label}: {'-' if amount < 0 else ''}₹{abs(amount):,}")
    return "\n".join(lines)


def payable_sources(policy: dict, chunks: list[Chunk]) -> list[str]:
    def doc(doc_type: str, contains: str = "") -> str | None:
        return next((c.source for c in chunks if c.meta.get("doc_type") == doc_type
                     and c.meta.get("status") == "in_force" and contains in c.source), None)
    sources = [doc("wording", f"_{policy['wording_version']}."), RATES_FILE]
    if set(filter(None, (policy["addons"] or "").split(","))):
        sources.append(doc("add-on wording"))
    return [s for s in sources if s] + ["database: claims, claim_items, policies"]


def answer(question: str, user: dict, scope, ctx, intent: str | None = None) -> Reply | None:
    """The deterministic answer, or None when no handler applies and search and the model take over.
    Runs after the guard and the scope check. A claim intent with no claim named returns None, except that an
    unknown claim number is answered not_found. intent, when given, is Jev's reading of the question (answer.respond
    passes it only after the checks); otherwise keyword_intent decides. The same checks apply either way."""
    intent = intent or keyword_intent(question)
    authorised = bool(scope.authorised)
    if authorised and intent not in AUTHORISED_INTENTS:
        return None  # answer.respond refuses: the letter covers status and payable only
    h = Handlers(question, user, scope, ctx)
    method = getattr(h, intent, None)
    if method is None:
        return None
    if intent in CLAIM_INTENTS:
        if not scope.claims:
            if scope.missing:
                return Reply(f"I find no claim {', '.join(scope.missing)} in LaneSure's claims database.",
                             "not_found", ["database: claims"])
            return None
        if intent in RECORD_INTENTS and user.get("role") not in STAFF:
            return None  # records are for staff; a customer's question goes on to search over what they may read
    return method()
