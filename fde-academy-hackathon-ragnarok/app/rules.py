"""Deterministic rules: the answers that turn on effective dates, withdrawals, approvals and timelines.

Everything is worked out in Python from the in-force document chunks (app/cache/chunks.json) and the
read-only claims database rows the caller passes in. No model is called and no model does arithmetic.

Sources. Only chunks that search.rule_source accepts are read: in force and not a record. Approval emails,
transcripts, claim files, the IT export, the FAQ and the brochure therefore never decide a rule, whatever they
say. The one exception is a withdrawn Annexure C endorsement (status superseded with an effective_to date):
it is part of the manual, not a record, and it governed the dates it stood for.

Every rule returns a Result: the value, the steps that led to it, and the source (file, locator) of each step.
Ported from the Ashadeepa fork's app/rules.py and app/ingest.py (parse_circular, parse_manual, parse_sop,
parse_bulletin_events, parse_labour_card, parse_garage_register), rewritten to read pypdf-text chunks and the
xlsx sheet chunks, so poppler is not needed.
"""
from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal

import config
from ingest import Chunk
from search import is_record, rule_source, wording_version_for, wording_versions

MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
          "November", "December"]
DATE = r"(\d{1,2})\s+(" + "|".join(MONTHS) + r")\s+(\d{4})"
MONEY = r"(?:₹|Rs\.?|INR)\s*([\d,]+)"
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]

# Database material -> Schedule A part group (xlsx label, wording label) and the addendum's verified field
PART_GROUPS = {
    "plastic": ("Rubber, nylon and plastic parts", "Rubber, nylon and plastic parts", "plastic"),
    "rubber": ("Rubber, nylon and plastic parts", "Rubber, nylon and plastic parts", "rubber"),
    "nylon": ("Rubber, nylon and plastic parts", "Rubber, nylon and plastic parts", "plastic"),
    "tyre": ("Tyres, tubes and batteries", "Tyres, tubes and batteries", "tyre"),
    "tube": ("Tyres, tubes and batteries", "Tyres, tubes and batteries", "tyre"),
    "battery": ("Tyres, tubes and batteries", "Tyres, tubes and batteries", "battery"),
    "fibreglass": ("Fibreglass components", "Fibreglass components", "fibreglass"),
    "glass": ("Glass", "Parts made of glass", "glass"),
}
DATABASE = "database"


# ---------------------------------------------------------------- result shape

@dataclass(frozen=True)
class Source:
    file: str
    locator: str


@dataclass
class Step:
    text: str
    source: Source | None = None


@dataclass
class Result:
    value: object
    steps: list[Step] = field(default_factory=list)
    extra: dict = field(default_factory=dict)

    @property
    def sources(self) -> list[Source]:
        """The sources of the steps, in order, each once."""
        return list(dict.fromkeys(s.source for s in self.steps if s.source is not None))


def _src(chunk: Chunk | None) -> Source | None:
    return Source(chunk.source, chunk.locator) if chunk is not None else None


# ---------------------------------------------------------------- small parsers

def as_date(value) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    return dt.date.fromisoformat(str(value)[:10])


def _opt_date(value) -> dt.date | None:
    return as_date(value) if value else None


def _dates(text: str) -> list[dt.date]:
    return [dt.date(int(y), MONTHS.index(m) + 1, int(d)) for d, m, y in re.findall(DATE, text)]


def _money(text: str) -> int:
    return int(text.replace(",", ""))


def _flat(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _fmt(day: dt.date) -> str:
    return f"{day.day} {MONTHS[day.month - 1]} {day.year}"


def _inr(n: int) -> str:
    """Indian digit grouping: 150000 -> ₹1,50,000."""
    s = str(abs(int(n)))
    head, tail = s[:-3], s[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ("-" if n < 0 else "") + "₹" + ",".join(groups + [tail])


def _para_no(locator: str) -> int:
    m = re.search(r"para(?:graph)? (\d+)", locator or "")
    return int(m.group(1)) if m else 0


fmt_date = _fmt  # public names for the handlers
inr = _inr


def intimation_days(loss_date, intimation_date) -> int:
    """Calendar days from the loss to the intimation."""
    return (as_date(intimation_date) - as_date(loss_date)).days


def completed_months(start, end) -> int:
    """Completed months from first registration to the date of loss (wording clause B5)."""
    start, end = as_date(start), as_date(end)
    months = (end.year - start.year) * 12 + end.month - start.month
    return months - 1 if end.day < start.day else months


def _is_flood(cause: str | None) -> bool:
    return bool(cause) and str(cause).lower().startswith(("flood", "rain", "water"))


# ---------------------------------------------------------------- circulars

@dataclass
class Effect:
    kind: str  # approval_limit, relief_intimation, photo_limit
    para: int
    values: dict


@dataclass
class Circular:
    number: str
    chunk: Chunk
    issued: dt.date | None
    effective_from: dt.date | None
    effective_to: dt.date | None
    region: str | None
    cities: frozenset[str] | None  # None: everywhere
    flood: bool
    intimated_from: dt.date | None
    intimated_before: dt.date | None
    loss_from: dt.date | None
    loss_to: dt.date | None
    paragraphs: dict[int, str]
    withdraws: list[tuple[str, dt.date, int]]
    effects: list[Effect]

    @property
    def source(self) -> Source:
        return _src(self.chunk)

    def para_source(self, n: int) -> Source:
        return Source(self.chunk.source, f"{self.chunk.locator}, paragraph {n}")


_NUMBER = re.compile(r"(?:Circular|Memo)\s+((?:LS/CL|[A-Z]{2}-\d)/\d{4}/\d+)")
_PARA = re.compile(r"(?:(?<=\s)|^)(\d{1,2})\.\s(?=[A-Z])")
_SIGNATURE = re.compile(r"(?<=\.)\s+(?:Head of Claims|Regional Claims Head)\b.*$")


def _paragraphs(body: str) -> dict[int, str]:
    """Numbered paragraphs 1, 2, 3... in order; a number that does not continue the run is text."""
    marks, want = [], 1
    for m in _PARA.finditer(body):
        if int(m.group(1)) == want:
            marks.append((want, m.start(), m.end()))
            want += 1
    paras = {}
    for i, (n, _, end) in enumerate(marks):
        stop = marks[i + 1][1] if i + 1 < len(marks) else len(body)
        paras[n] = body[end:stop].strip()
    if marks:
        last = marks[-1][0]
        paras[last] = _SIGNATURE.sub("", paras[last]).strip()
    return paras


def parse_circular(chunk: Chunk, regions: dict[str, list[str]]) -> Circular | None:
    flat = _flat(chunk.text)
    number = _NUMBER.search(flat)
    if not number:
        return None
    meta = chunk.meta
    subject = (re.search(r"Subject: (.*?)(?= 1\. [A-Z])", flat) or [None, ""])[1]
    body = flat.split("Subject:", 1)[-1]
    body = body[len(subject) + 1:] if subject else body
    paras = _paragraphs(body)
    first = paras.get(1, "")
    region = meta.get("region")
    if region in regions:
        cities = frozenset(c.lower() for c in regions[region])
    elif region:
        cities = frozenset(c.strip().lower() for c in re.split(r",| and ", region) if c.strip())
    else:
        cities = None
    window = re.search(r"intimated on or after " + DATE + r"(?: and before " + DATE + ")?", first)
    win = _dates(window.group(0)) if window else []
    losses = re.search(r"losses\b[^.]*?between " + DATE + " and " + DATE, first)
    loss = _dates(losses.group(0))[-2:] if losses else []
    withdraws, effects = [], []
    for n, p in paras.items():
        if m := re.search(r"(LS/CL/\d{4}/\d+)[^.]*?is withdrawn with effect from " + DATE, p):
            withdraws.append((m.group(1), _dates(m.group(0))[-1], n))
        if m := re.search(r"Claims Executive (?:may )?approves? a payable amount up to " + MONEY, p):
            manager = re.search(r"up to " + MONEY + r" is approved by a Claims Manager", p)
            effects.append(Effect("approval_limit", n, {
                "executive": _money(m.group(1)), "manager": _money(manager.group(1)) if manager else None}))
        if m := re.search(r"intimated within (\d+) days of the loss is treated as intimated on time", p):
            effects.append(Effect("relief_intimation", n, {"days": int(m.group(1))}))
        if m := re.search(r"assessed on photographs when the (?:garage )?estimate is up to " + MONEY, p):
            start = re.search(r"(?:With effect from|From) " + DATE, p)
            effects.append(Effect("photo_limit", n, {
                "limit": _money(m.group(1)), "class": "collision" if "collision claim" in p else "any",
                "from": _dates(start.group(0))[0] if start else None, "basis": "garage estimate"}))
        if m := re.search(r"payable amount is up to " + MONEY + r", the claim may be settled on photographs", p):
            effects.append(Effect("photo_limit", n, {
                "limit": _money(m.group(1)), "class": "any", "from": None, "basis": "assessed payable amount"}))
    issued = _opt_date(meta.get("doc_date"))
    return Circular(
        number=number.group(1), chunk=chunk, issued=issued,
        effective_from=_opt_date(meta.get("effective_from")) or issued,
        effective_to=_opt_date(meta.get("effective_to")), region=region, cities=cities,
        flood=bool(re.search(r"flood|rainfall|waterlogging", subject + " " + first, re.I)),
        intimated_from=win[0] if win else None, intimated_before=win[1] if len(win) > 1 else None,
        loss_from=loss[0] if loss else None, loss_to=loss[1] if len(loss) > 1 else None,
        paragraphs=paras, withdraws=withdraws, effects=effects)


# ---------------------------------------------------------------- the rules

class Rules:
    def __init__(self, chunks: list[Chunk], today=None):
        self.today = as_date(today or config.scenario_date())
        self.chunks = [c for c in chunks if rule_source(c.meta)]
        # A withdrawn endorsement governed the days it stood for; it is manual text, never a record.
        self.withdrawn_endorsements = [
            c for c in chunks if not is_record(c.meta) and c.meta.get("status") == "superseded"
            and c.meta.get("endorsement") and c.meta.get("effective_to")]
        # Proposed endorsements are kept only to say that they were not applied; they are never a source.
        self._proposed = [c for c in chunks if not is_record(c.meta) and c.meta.get("status") == "proposed"
                          and c.meta.get("endorsement")]
        self._versions = wording_versions(self.chunks)
        self._regions = self._parse_regions()
        self.circulars = [c for c in (parse_circular(ch, self._regions) for ch in self.chunks
                                      if ch.meta.get("doc_type") in ("circular", "memo")) if c]

    # ------------------------------------------------ lookups

    def _find(self, pred) -> Chunk | None:
        return next((c for c in self.chunks if pred(c)), None)

    def _manual(self, clause: str) -> Chunk | None:
        return self._find(lambda c: c.meta.get("doc_type") == "manual" and c.meta.get("clause") == clause)

    def _sop(self, section: str) -> Chunk | None:
        return self._find(lambda c: c.meta.get("doc_type") == "SOP" and c.meta.get("clause") == section)

    def _wording(self, version: str, clause: str) -> Chunk | None:
        return self._find(lambda c: c.meta.get("doc_type") == "wording"
                          and c.meta.get("wording_version") == version and c.meta.get("clause") == clause)

    def clause(self, doc_type: str, clause: str, version: str | None = None) -> Chunk | None:
        """The rule-source chunk of this document type and clause (wording version when given), or None."""
        return self._find(lambda c: c.meta.get("doc_type") == doc_type and c.meta.get("clause") == clause
                          and (version is None or c.meta.get("wording_version") == version))

    def _parse_regions(self) -> dict[str, list[str]]:
        regions = {}
        for c in self.chunks:
            if c.meta.get("doc_type") == "manual":
                for name, cities in re.findall(r"Region ([A-Z][a-z]+-\d): The claims region made up of ([^.]*)\.",
                                               _flat(c.text)):
                    regions[name] = [x.strip() for x in re.split(r",| and ", cities) if x.strip()]
        return regions

    def circular(self, number: str) -> Circular | None:
        return next((c for c in self.circulars if c.number == number), None)

    # ------------------------------------------------ wording (clause A2)

    def wording_for_start(self, start) -> Result:
        start = as_date(start)
        version = wording_version_for(start.isoformat(), self._versions)
        if version is None:
            return Result(None, [Step(f"No in-force wording was in effect on {_fmt(start)}.")])
        step = Step(f"A policy starting {_fmt(start)} is governed by wording {version}, in force for policies "
                    f"starting from {_fmt(as_date(self._versions[version]))} (clause A2).",
                    _src(self._wording(version, "A2")))
        return Result(version, [step], {"start_date": start})

    def wording_for_policy(self, policy: dict, on=None) -> Result:
        """The wording that governs the policy, by its start date (clause A2), never by the loss date."""
        result = self.wording_for_start(policy["start_date"])
        recorded = policy.get("wording_version")
        if recorded and result.value and recorded != result.value:
            result.steps.append(Step(f"The policy record says {recorded}; the start date decides, so "
                                     f"{result.value} applies.", Source(DATABASE, f"policies, {policy.get('policy_no')}")))
        result.extra["record_version"] = recorded
        return result

    def intimation_window(self, version: str) -> Result:
        """Clause F1 of the wording: (number, 'hours' | 'days')."""
        chunk = self._wording(version, "F1")
        m = re.search(r"within (\d+) (hours|days) of the loss", _flat(chunk.text)) if chunk else None
        if not m:
            return Result(None, [Step(f"No intimation clause found in wording {version}.")])
        value = (int(m.group(1)), m.group(2))
        return Result(value, [Step(f"Wording {version} clause F1: intimate within {value[0]} {value[1]} of the loss.",
                                   _src(chunk))])

    # ------------------------------------------------ circulars in force

    def circular_in_force(self, circular, on=None, claim: dict | None = None) -> Result:
        """Whether the circular (or regional memo) applies on the date: issued and effective, not withdrawn by a
        later circular (manual 2.3), not lapsed (2.2), and, when a claim is given, for that claim's region
        (2.6), flood class, intimation window and loss period."""
        circ = circular if isinstance(circular, Circular) else self.circular(circular)
        if circ is None:
            return Result(False, [Step(f"Circular {circular} is not among the in-force circulars held.")])
        on = as_date(on or self.today)
        src = circ.source

        def no(text, source=src):
            return Result(False, [Step(f"{circ.number}: {text}", source)], {"circular": circ})

        if circ.effective_from and on < circ.effective_from:
            return no(f"not in force before {_fmt(circ.effective_from)}.")
        for other in self.circulars:
            for target, start, para in other.withdraws:
                if target == circ.number and on >= start:
                    return no(f"withdrawn with effect from {_fmt(start)} by {other.number} (manual 2.3).",
                              other.para_source(para))
        if circ.effective_to and on > circ.effective_to:
            return no(f"lapsed after {_fmt(circ.effective_to)} (manual 2.2).")
        steps = [Step(f"{circ.number} is in force on {_fmt(on)}.", src)]
        if claim is not None:
            city = (claim.get("loss_city") or "").lower()
            if circ.cities is not None and city not in circ.cities:
                where = f"Region {circ.region}" if circ.region in self._regions else ", ".join(sorted(circ.cities))
                return no(f"applies only to {where}; the claim is in {claim.get('loss_city') or 'an unknown city'} "
                          "(manual 2.6).")
            if circ.flood and not _is_flood(claim.get("cause")):
                return no(f"applies only to flood and rainfall claims; the cause is {claim.get('cause')}.")
            intimated = _opt_date(claim.get("intimation_date"))
            if circ.intimated_from and (intimated is None or intimated < circ.intimated_from):
                return no(f"applies to claims intimated on or after {_fmt(circ.intimated_from)}.",
                          circ.para_source(1))
            if circ.intimated_before and (intimated is None or intimated >= circ.intimated_before):
                return no(f"applies to claims intimated before {_fmt(circ.intimated_before)}.", circ.para_source(1))
            loss = _opt_date(claim.get("loss_date"))
            if circ.loss_from and (loss is None or not circ.loss_from <= loss <= (circ.loss_to or loss)):
                return no(f"applies to losses between {_fmt(circ.loss_from)} and {_fmt(circ.loss_to)}.",
                          circ.para_source(1))
            steps.append(Step(f"{circ.number} covers this claim (region, class and dates).", circ.para_source(1)))
        return Result(True, steps, {"circular": circ})

    # ------------------------------------------------ approval authority (SOP 5, manual 8)

    def approver(self, payable_amount, claim: dict, on=None, total_loss: bool = False) -> Result:
        """Who approves the payable amount: SOP section 5, as varied by any circular or memo in force on the day
        of approval for the claim's region and class (manual 8.1). Decided by the payable amount (8.2)."""
        on = as_date(on or self.today)
        sop = self._sop("5")
        text = _flat(sop.text) if sop else ""
        exe = re.search(r"Claims Executive approves a payable amount up to " + MONEY, text)
        man = re.search(r"Claims Manager approves up to " + MONEY, text)
        if not (exe and man):
            return Result(None, [Step("SOP section 5 approval limits could not be read.", _src(sop))])
        executive, manager = _money(exe.group(1)), _money(man.group(1))
        steps = [Step(f"SOP section 5: a Claims Executive approves up to {_inr(executive)}, a Claims Manager up to "
                      f"{_inr(manager)}, the Head of Claims above that and every constructive total loss.", _src(sop)),
                 Step("Authority is the one in force on the day the amount is approved, as varied by circulars for "
                      "the region and class (manual 8.1).", _src(self._manual("8.1")))]
        extra = {"amount": payable_amount, "executive_limit": executive, "manager_limit": manager}
        if total_loss:
            steps.append(Step("A constructive total loss goes to the Head of Claims (manual 8.3).",
                              _src(self._manual("8.3"))))
            return Result("Head of Claims", steps, extra)
        for circ in sorted(self.circulars, key=lambda c: c.effective_from or dt.date.min):
            for e in circ.effects:
                if e.kind != "approval_limit":
                    continue
                check = self.circular_in_force(circ, on, claim)
                if not check.value:
                    steps.append(Step(f"Not applied: {check.steps[-1].text}", check.steps[-1].source))
                    continue
                executive = e.values["executive"]
                manager = e.values["manager"] or manager
                steps.append(Step(f"{circ.number} paragraph {e.para}: for this claim a Claims Executive approves up "
                                  f"to {_inr(executive)}, a Claims Manager up to {_inr(manager)}.",
                                  circ.para_source(e.para)))
        extra.update(executive_limit=executive, manager_limit=manager)
        if payable_amount is None:
            steps.append(Step("No payable amount has been worked out, and authority follows the payable amount, "
                              "not the estimate (manual 8.2).", _src(self._manual("8.2"))))
            return Result(None, steps, extra)
        amount = int(payable_amount)
        role = ("Claims Executive" if amount <= executive else "Claims Manager" if amount <= manager
                else "Head of Claims")
        steps.append(Step(f"The payable amount {_inr(amount)} is "
                          + (f"within the Claims Executive limit of {_inr(executive)}" if role == "Claims Executive"
                             else f"above {_inr(executive)} and within {_inr(manager)}" if role == "Claims Manager"
                             else f"above the Claims Manager limit of {_inr(manager)}")
                          + f": {role} (manual 8.2).", _src(self._manual("8.2"))))
        if claim.get("claim_no"):
            steps.append(Step(f"Claim {claim['claim_no']}: {claim.get('cause')}, {claim.get('loss_city')}, intimated "
                              f"{claim.get('intimation_date')}.", Source(DATABASE, f"claims, {claim['claim_no']}")))
        return Result(role, steps, extra)

    # ------------------------------------------------ intimation (clause F1 and relief circulars)

    def intimation(self, claim: dict, policy: dict, on=None) -> Result:
        """Whether the claim was intimated on time: the governing wording's F1 window, relaxed by any relief
        circular that covers the claim's city, class and loss date. A relief circular counts when it applied on
        the intimation date or applies on the date asked (it may be issued after the intimation)."""
        on = as_date(on or self.today)
        version = self.wording_for_policy(policy)
        window = self.intimation_window(version.value) if version.value else Result(None)
        steps = version.steps + window.steps
        if window.value is None:
            return Result(None, steps)
        n, unit = window.value
        days = intimation_days(claim["loss_date"], claim["intimation_date"])
        limit_days = n if unit == "days" else n / 24  # dates only: 48 hours is two calendar days
        on_time = days <= limit_days
        steps.append(Step(f"Loss {claim['loss_date']}, intimated {claim['intimation_date']}: {days} days, "
                          + ("within" if on_time else "outside") + f" the {n} {unit} of F1.",
                          Source(DATABASE, f"claims, {claim.get('claim_no')}")))
        extra = {"days": days, "window": window.value, "version": version.value, "relief": None}
        for circ in self.circulars:
            for e in circ.effects:
                if e.kind != "relief_intimation":
                    continue
                check = self.circular_in_force(circ, claim["intimation_date"], claim)
                if not check.value:
                    check = self.circular_in_force(circ, on, claim)
                if not check.value:
                    continue
                relief_ok = days <= e.values["days"]
                steps.append(Step(f"{circ.number} paragraph {e.para}: for this loss a claim intimated within "
                                  f"{e.values['days']} days is on time; {days} days is "
                                  + ("within" if relief_ok else "outside") + " that.", circ.para_source(e.para)))
                extra["relief"] = circ.number
                on_time = on_time or relief_ok
        return Result(on_time, steps, extra)

    # ------------------------------------------------ garages (register and bulletins, manual 12.1)

    def _register(self) -> tuple[dt.date | None, dict[str, tuple[dict, Chunk]]]:
        as_of, rows = None, {}
        for c in self.chunks:
            if c.meta.get("doc_type") != "garage list":
                continue
            for line in c.text.splitlines():
                if as_of is None and (d := _dates(line)) and "as of" in line:
                    as_of = d[0]
                cells = [x.strip() for x in line.split("|")]
                if len(cells) >= 4 and re.fullmatch(r"G-\d+", cells[0]):
                    rows[cells[0]] = ({"name": cells[1], "city": cells[2], "cashless": cells[3].lower() == "yes",
                                       "since": cells[4] if len(cells) > 4 else ""}, c)
        return as_of, rows

    def _garage_events(self, garage_id: str) -> list[dict]:
        """The garage's suspended / cashless events, oldest first. Tie-break for events on the same day: the later
        bulletin file wins, then the later paragraph and line within that bulletin. A repeat of an event in a
        later bulletin moves it to that bulletin's place, so the later word still wins."""
        events, corrections = [], []
        bulletins = sorted((c for c in self.chunks if c.meta.get("doc_type") == "bulletin"),
                           key=lambda c: (c.source, _para_no(c.locator)))
        for c in bulletins:
            for line in c.text.splitlines():
                line = line.strip("-* ").strip()
                if f"garage {garage_id} " not in line and not line.endswith(f"garage {garage_id}"):
                    continue
                if m := re.search(r"Correction.*?garage (G-\d+).*?(?:returned to|back in|joined) the cashless network "
                                  r"from " + DATE + r", not " + DATE, line):
                    if m.group(1) == garage_id:
                        new, old = _dates(m.group(0))[-2:]
                        corrections.append({"date": new, "replaces": old, "chunk": c})
                    continue
                if m := re.search(r"From " + DATE + r", garage (G-\d+) .*?(is suspended|is back in|has joined|"
                                  r"has returned|returned)", line):
                    if m.group(4) == garage_id:
                        kind = "suspended" if "suspended" in m.group(5) else "cashless"
                        when = _dates(m.group(0))[0]
                        events = [e for e in events if not (e["date"] == when and e["kind"] == kind)]
                        events.append({"date": when, "kind": kind, "chunk": c, "line": line})
        for fix in corrections:
            for e in events:
                if e["kind"] == "cashless" and e["date"] == fix["replaces"]:
                    e["date"], e["corrected_by"] = fix["date"], fix["chunk"]
        return sorted(events, key=lambda e: e["date"])  # stable: same-day events keep bulletin and line order

    def garage_status(self, garage_id: str, on=None) -> Result:
        """Cashless on the date: the register (as of its date) as changed by the bulletins up to the date
        (manual 1.15, 12.1). Before the register's date, the last bulletin event on or before the date decides."""
        on = as_date(on or self.today)
        as_of, rows = self._register()
        row, reg_chunk = rows.get(garage_id, (None, None))
        events = self._garage_events(garage_id)
        rule = Step("A garage is cashless on a date as the network register, changed by the bulletins up to that "
                    "date, shows (manual 12.1).", _src(self._manual("12.1")))
        steps = [rule]

        def event_step(e):
            fixed = f" (date corrected in {e['corrected_by'].source})" if e.get("corrected_by") else ""
            src = _src(e.get("corrected_by") or e["chunk"])
            what = "suspended from" if e["kind"] == "suspended" else "back in / joined"
            return Step(f"{garage_id} {what} the cashless network from {_fmt(e['date'])}{fixed}.", src)

        if row is not None and as_of is not None and on >= as_of:
            state = row["cashless"]
            steps.append(Step(f"Register as of {_fmt(as_of)}: {garage_id} {row['name']} cashless "
                              f"{'Yes' if state else 'No'}.", _src(reg_chunk)))
            before = [e for e in events if e["date"] <= as_of]
            if before and (before[-1]["kind"] == "cashless") == state:
                steps.append(event_step(before[-1]))  # the bulletin the register already reflects
            elif before:
                steps.append(Step(f"An earlier bulletin differs from the register; the register, as the later "
                                  "document, is followed (manual 2.9).", _src(self._manual("2.9"))))
            for e in events:
                if as_of < e["date"] <= on:
                    state = e["kind"] == "cashless"
                    steps.append(event_step(e))
        else:
            past = [e for e in events if e["date"] <= on]
            if past:
                state = past[-1]["kind"] == "cashless"
                steps.append(event_step(past[-1]))
            elif events:
                state = events[0]["kind"] == "suspended"  # a later suspension means it was in the network before
                steps.append(Step(f"No change to {garage_id} on or before {_fmt(on)}; the next bulletin event is on "
                                  f"{_fmt(events[0]['date'])}.", _src(events[0]["chunk"])))
            elif row is not None:
                state = row["cashless"]
                steps.append(Step(f"Register: {garage_id} cashless {'Yes' if state else 'No'}.", _src(reg_chunk)))
            else:
                return Result(None, steps + [Step(f"{garage_id} is not in the network register or any bulletin.")])
            if state and row is not None and row["since"] and on.isoformat()[:7] < row["since"]:
                state = False
                steps.append(Step(f"{garage_id} joined the network in {row['since']}.", _src(reg_chunk)))
        steps.append(Step(f"{garage_id} {'is' if state else 'is not'} a cashless network garage on {_fmt(on)}."))
        return Result(state, steps, {"garage": row, "events": [(e["date"], e["kind"]) for e in events]})

    # ------------------------------------------------ towing (manual 7.3, 1.14, Annexure C)

    def towing_limit(self, city: str | None, on=None) -> Result:
        """The towing limit for a loss in the city: section 7.3 by Metro City (1.14), as amended by an Annexure C
        endorsement that is approved and effective on the date. A proposed endorsement has no effect."""
        on = as_date(on or self.today)
        s73, s114, annex = self._manual("7.3"), self._manual("1.14"), self._manual("Annexure C")
        m = re.search(r"towing up to " + MONEY + r" per claim when the loss happens within a Metro City, and up to "
                      + MONEY, _flat(s73.text)) if s73 else None
        metros = re.search(r"Metro City: [^:]*: (.*?)\. A city not named", _flat(s114.text)) if s114 else None
        if not (m and metros):
            return Result(None, [Step("Section 7.3 or definition 1.14 could not be read.", _src(s73))])
        metro_list = [x.strip() for x in re.split(r",| and ", metros.group(1)) if x.strip()]
        metro = bool(city) and city.strip().lower() in {x.lower() for x in metro_list}
        limit = _money(m.group(1) if metro else m.group(2))
        steps = [Step(f"{city} is {'a' if metro else 'not a'} Metro City (definition 1.14: "
                      f"{', '.join(metro_list)}).", _src(s114)),
                 Step(f"Section 7.3: towing up to {_inr(limit)} per claim for a loss "
                      f"{'within' if metro else 'outside'} a Metro City.", _src(s73)),
                 Step("Annexure C: an endorsement takes effect on its effective date only when approved; a proposed "
                      "endorsement has no effect.", _src(annex))]
        applied = None
        for c in sorted(self.chunks + self.withdrawn_endorsements,
                        key=lambda c: c.meta.get("effective_from") or ""):
            if c.meta.get("amends") != "7.3" or not c.meta.get("endorsement"):
                continue
            text = _flat(c.text)
            scope = "outside" if "outside a Metro City" in text else "within" if "within a Metro City" in text else None
            amount = re.search(MONEY, text)
            if scope != ("within" if metro else "outside") or not amount:
                continue
            start, end = _opt_date(c.meta.get("effective_from")), _opt_date(c.meta.get("effective_to"))
            if start and start <= on and (end is None or on < end):
                applied = (c, _money(amount.group(1)))
            elif end and on >= end:
                steps.append(Step(f"Endorsement {c.meta['endorsement']} was withdrawn on {_fmt(end)}; not applied."))
            elif start and on < start:
                steps.append(Step(f"Endorsement {c.meta['endorsement']} takes effect only from {_fmt(start)}."))
        for c in self._proposed:
            if c.meta.get("amends") == "7.3":
                steps.append(Step(f"Endorsement {c.meta['endorsement']} is proposed, not approved: no effect."))
        if applied:
            chunk, limit = applied
            steps.append(Step(f"Endorsement {chunk.meta['endorsement']} (approved, effective "
                              f"{_fmt(as_date(chunk.meta['effective_from']))}) sets the limit at {_inr(limit)} per "
                              "claim.", _src(chunk)))
        steps.append(Step(f"Towing limit: {_inr(limit)} per claim."))
        return Result(limit, steps, {"metro": metro,
                                     "endorsement": applied[0].meta["endorsement"] if applied else None})

    # ------------------------------------------------ photo assessment limit (SOP 4 and the circular chain)

    def photo_limit(self, claim_class: str, on=None, city: str | None = None, loss_date=None) -> Result:
        """Up to what amount a claim of this class (collision or flood) may be assessed on photographs, on the
        date: SOP section 4, replaced by the latest circular in force that covers the class (manual 2.3)."""
        on = as_date(on or self.today)
        klass = "flood" if _is_flood(claim_class) else str(claim_class).lower()
        sop = self._sop("4")
        m = re.search(r"physical survey when the garage estimate exceeds " + MONEY, _flat(sop.text)) if sop else None
        if not m:
            return Result(None, [Step("SOP section 4 could not be read.", _src(sop))])
        limit, basis = _money(m.group(1)), "garage estimate"
        steps = [Step(f"SOP section 4: a garage estimate up to {_inr(limit)} is assessed on photographs.", _src(sop))]
        decided_by = None
        claim_like = {"cause": klass, "loss_city": city, "loss_date": loss_date, "intimation_date": None}
        chain = []
        for circ in self.circulars:
            for e in circ.effects:
                if e.kind == "photo_limit":
                    chain.append((e.values["from"] or circ.effective_from or dt.date.min, circ, e))
        for start, circ, e in sorted(chain, key=lambda x: x[0]):
            if e.values["class"] not in ("any", klass) or (circ.flood and klass != "flood"):
                continue  # the circular is for another class of claim
            scoped = circ.cities is not None or circ.flood or circ.loss_from is not None
            check = self.circular_in_force(circ, on, claim_like if scoped else None)
            if not check.value:
                steps.append(Step(f"Not applied: {check.steps[-1].text}", check.steps[-1].source))
                continue
            if start > on:
                steps.append(Step(f"Not applied: {circ.number} paragraph {e.para} takes effect from {_fmt(start)}.",
                                  circ.para_source(e.para)))
                continue
            limit, basis, decided_by = e.values["limit"], e.values["basis"], circ.number
            steps.append(Step(f"{circ.number} paragraph {e.para}: up to {_inr(limit)} ({basis}) for "
                              f"{'collision' if e.values['class'] == 'collision' else klass} claims.",
                              circ.para_source(e.para)))
        steps.append(Step(f"Photo assessment limit on {_fmt(on)} for a {klass} claim: {_inr(limit)} ({basis})."))
        return Result(limit, steps, {"basis": basis, "circular": decided_by})

    # ------------------------------------------------ depreciation (Schedule A, rate addendum)

    def _addendum(self) -> tuple[Chunk | None, Chunk | None]:
        table = self._find(lambda c: (c.meta.get("verified_fields") or {}).get("effective_policy_start"))
        text = self._find(lambda c: table is not None and c.source == table.source and c is not table
                          and "replace Schedule A" in _flat(c.text))
        return table, text

    @staticmethod
    def _metal_bands(text: str) -> list[tuple[float, int]]:
        """(up to and including month, rate) from Schedule A or addendum metal rows."""
        bands = []
        for line in text.splitlines():
            if "%" not in line or not re.search(r"month|year", line, re.I):
                continue
            rate = int(re.findall(r"(\d+)%", line)[-1])
            if m := re.search(r"not exceeding (\d+) (months?|years?)", line, re.I):
                n, unit = int(m.group(1)), m.group(2)
            elif m := re.search(r"(\d+) (months?|years?)? ?to (\d+) (months?|years?)", line, re.I):
                n, unit = int(m.group(3)), m.group(4)
            elif re.search(r"exceeding|above", line, re.I):
                bands.append((float("inf"), rate))
                continue
            else:
                continue
            bands.append((n * (12 if unit.lower().startswith("year") else 1), rate))
        return bands

    @staticmethod
    def _group_rate(text: str, label: str) -> int | None:
        m = re.search(re.escape(label) + r"\s*\|?\s*:?\s*(\d+%|Nil)", text)
        return None if not m else 0 if m.group(1) == "Nil" else int(m.group(1).rstrip("%"))

    def dep_rate(self, policy: dict, material: str, loss_date=None) -> Result:
        """Depreciation (percent) on a replaced part: Schedule A of the governing wording, from the rate table
        06_Rate_Tables.xlsx checked against the wording, or the rate addendum's table when the policy starts on
        or after the addendum's date. Metal goes by vehicle age, so it needs the registration and loss dates."""
        mat = (material or "").strip().lower()
        start = as_date(policy["start_date"])
        table, intro = self._addendum()
        fields = (table.meta.get("verified_fields") or {}) if table else {}
        if table and fields.get("effective_policy_start") and start >= as_date(fields["effective_policy_start"]):
            steps = [Step(f"Rate Card Addendum: its table replaces Schedule A for policies starting on or after "
                          f"{_fmt(as_date(fields['effective_policy_start']))}; this policy starts {_fmt(start)}.",
                          _src(intro or table))]
            if mat == "metal":
                return self._metal(policy, loss_date, self._metal_bands(table.text), steps, _src(table))
            group = PART_GROUPS.get(mat)
            rate = fields.get("rates", {}).get(group[2]) if group else None
            if rate is None:
                return Result(None, steps + [Step(f"{material!r} is not a part group in the addendum's table.")])
            steps.append(Step(f"Revised Schedule A: {group[1]} {rate}%.", _src(table)))
            return Result(int(rate), steps, {"table": "addendum"})
        version = self.wording_for_policy(policy)
        steps = list(version.steps)
        schedule = self._wording(version.value, "Schedule A") if version.value else None
        if schedule is None:
            return Result(None, steps + [Step(f"No Schedule A found for wording {version.value}.")])
        if mat == "metal":
            return self._metal(policy, loss_date, self._metal_bands(schedule.text), steps, _src(schedule))
        group = PART_GROUPS.get(mat)
        if group is None:
            return Result(None, steps + [Step(f"{material!r} is not a Schedule A part group (consumables are "
                                              "governed by clauses C4 and C4A).", _src(schedule))])
        wording_rate = self._group_rate(schedule.text, group[1])
        sheet = self._find(lambda c: c.meta.get("doc_type") == "rate table" and c.meta.get("sheet") == "Depreciation")
        sheet_rate = None
        if sheet is not None:
            lines = sheet.text.splitlines()
            header = next((ln for ln in lines if ln.startswith("Part group")), "")
            cols = [re.search(r"\bv\d+\b", h).group(0) if re.search(r"\bv\d+\b", h) else None
                    for h in header.split("|")]
            row = next((ln for ln in lines if ln.split("|")[0].strip() == group[0]), None)
            if row and version.value in cols:
                cell = row.split("|")[cols.index(version.value)].strip()
                sheet_rate = 0 if cell.lower() == "nil" else int(cell.rstrip("%"))
        if sheet_rate is not None:
            steps.append(Step(f"Rate table, {group[0]}, wording {version.value}: {sheet_rate}%.", _src(sheet)))
        else:
            steps.append(Step(f"The rate table has no column for wording {version.value}; Schedule A of the "
                              "wording is read directly.", _src(sheet)))
        if wording_rate is None:
            return Result(sheet_rate, steps, {"table": "rate table"})
        if sheet_rate is not None and sheet_rate != wording_rate:
            steps.append(Step(f"The rate table differs from the wording ({sheet_rate}% against {wording_rate}%); the "
                              "governing wording prevails (manual 2.1).", _src(self._manual("2.1"))))
        steps.append(Step(f"Wording {version.value} Schedule A: {group[1]} {wording_rate}%.", _src(schedule)))
        return Result(wording_rate, steps, {"table": "Schedule A", "version": version.value})

    def _metal(self, policy, loss_date, bands, steps, source) -> Result:
        if not (loss_date and policy.get("registration_date") and bands):
            return Result(None, steps + [Step("Metal parts go by vehicle age: the registration date and the date of "
                                              "loss are needed.", source)])
        months = completed_months(policy["registration_date"], loss_date)
        rate = next((r for upto, r in bands if months <= upto), None)
        if rate is None:
            return Result(None, steps + [Step(f"No metal band covers a vehicle age of {months} completed months.",
                                              source)], {"age_months": months})
        steps.append(Step(f"Vehicle age {months} completed months at the loss: metal parts {rate}%.", source))
        return Result(rate, steps, {"age_months": months})

    # ------------------------------------------------ labour (labour card, manual 12.2)

    def labour_rate(self, operation: str, tier: int | None = None, garage: dict | None = None) -> Result:
        """The labour card rate for the operation at the city tier: base rate x tier multiplier, rounded to the
        rupee (the card's ROUND formula). The tier comes from the garage master record (manual 12.2)."""
        steps = [Step("Labour is the base rate multiplied by the city-tier multiplier (manual 12.2).",
                      _src(self._manual("12.2")))]
        if garage is not None:
            tier = garage.get("city_tier")
            steps.append(Step(f"Garage {garage.get('garage_id')} {garage.get('name')}, {garage.get('city')}: city tier "
                              f"{tier}.", Source(DATABASE, f"garages, {garage.get('garage_id')}")))
        if tier is None:
            return Result(None, steps + [Step("The city tier is not known.")])
        card = self._find(lambda c: c.meta.get("doc_type") == "labour card" and "Base rate" in c.text)
        mult = self._find(lambda c: c.meta.get("doc_type") == "labour card" and "Multiplier" in c.text
                          and "Base rate" not in c.text)
        if card is None or mult is None:
            return Result(None, steps + [Step("The labour card could not be read.")])
        header = next(ln for ln in card.text.splitlines() if "Base rate" in ln).split("|")
        col = next((i for i, h in enumerate(header) if re.search(rf"Tier {int(tier)}\b", h)), None)
        row = next((ln.split("|") for ln in card.text.splitlines()
                    if ln.split("|")[0].strip().lower() == operation.strip().lower()), None)
        factor = re.search(rf"Tier {int(tier)}\s*\|\s*([\d.]+)", mult.text)
        if col is None or row is None or factor is None:
            return Result(None, steps + [Step(f"No labour rate for {operation!r} at tier {tier}.", _src(card))])
        base, multiplier = Decimal(row[2].strip()), Decimal(factor.group(1))
        computed = int((base * multiplier).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        card_value = int(Decimal(row[col].strip()))
        steps.append(Step(f"{row[0].strip()}: base rate {_inr(int(base))} {row[1].strip()}.", _src(card)))
        steps.append(Step(f"Tier {tier} multiplier {multiplier} (hidden Multipliers sheet).", _src(mult)))
        steps.append(Step(f"ROUND({int(base)} x {multiplier}) = {_inr(computed)}"
                          + ("" if computed == card_value else f"; the card shows {_inr(card_value)}") + ".",
                          _src(card)))
        return Result(computed, steps, {"tier": tier, "base": int(base), "multiplier": float(multiplier)})

    # ------------------------------------------------ grievance (policy R2)

    def grievance_due(self, call_date, days: int | None = None) -> Result:
        """The date by which a grievance raised on call_date must be resolved: clause R2 (calendar days)."""
        call = as_date(call_date)
        r2 = self._find(lambda c: c.meta.get("doc_type") == "grievance policy" and c.meta.get("clause") == "R2")
        m = re.search(r"resolves it within (\d+) days", _flat(r2.text)) if r2 else None
        if days is None:
            if not m:
                return Result(None, [Step("Clause R2 could not be read.", _src(r2))])
            days = int(m.group(1))
        due = call + dt.timedelta(days=days)
        return Result(due, [Step(f"Clause R2: a grievance is resolved within {days} days.", _src(r2)),
                            Step(f"Raised {_fmt(call)} + {days} days = {_fmt(due)}.")], {"days": days})

    def year_for_weekday(self, day: int, month: int, weekday: str, on=None) -> Result:
        """The year in which day/month fell on the weekday, the latest one on or before the date asked. Used when
        a recording gives a weekday and a date but no year; the answer must say the year was inferred."""
        on = as_date(on or self.today)
        want = WEEKDAYS.index(weekday.strip().lower())
        for year in range(on.year, on.year - 12, -1):
            try:
                candidate = dt.date(year, month, day)
            except ValueError:
                continue
            if candidate <= on and candidate.weekday() == want:
                return Result(year, [Step(f"{weekday.capitalize()} {day} {MONTHS[month - 1]}: the latest such date "
                                          f"on or before {_fmt(on)} is in {year} (year inferred from the weekday).")])
        return Result(None, [Step(f"No {weekday} {day} {MONTHS[month - 1]} in the last twelve years.")])
