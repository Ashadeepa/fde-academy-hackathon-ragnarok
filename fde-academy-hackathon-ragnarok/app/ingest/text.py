"""Loaders for files with a text layer: PDF, Markdown, DOCX, CSV and XLSX.

load_text never raises. A damaged or unreadable file returns [] and is recorded in
app/cache/ingest_report.json; a password-protected file becomes one "restricted" chunk with no content.
Text that addresses an AI assistant is kept as data, never acted on.

Chunks are clause-level where the document has clauses (merge M2, splitter ported from the
Ashadeepa/fde-academy-hackathon-ragnarok team's ingest and rewritten for pypdf text, so no poppler is needed):
a wording, add-on wording, guideline, grievance policy or other insurer's wording gives one chunk per clause
("page 2, clause F1") and per schedule; the Motor Claims Manual one per section ("page 5, section 7.3"),
annexure situation, question and Annexure C endorsement; a DOCX SOP one per numbered section, with each
tracked change as its own "proposed" chunk. Each clause chunk starts with the document label and the
section heading it sits under. A spreadsheet gives one chunk per group of rows of every sheet, hidden sheets
included, with formula values recomputed where the file has no cached value.

meta.status is one of search.STATUSES; meta.doc_type names the kind of document (records such as emails and
transcripts are flagged by it, see search.RECORD_TYPES); policy wordings carry meta.wording_version.
"""
import csv
import io
import json
import re
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import docx
import openpyxl
from docx.oxml.ns import qn
from docx.text.run import Run
from pypdf import PdfReader

from config import APP_DIR
from ingest import Chunk

REPORT_PATH = APP_DIR / "cache" / "ingest_report.json"

# (substring of the path, doc_type); the first match wins, so other insurers come before wording
DOC_TYPES = [
    ("21_Other_Insurers/", "other insurer"),
    ("17_Surveyor_Field_Notes/", "claim file"),
    ("18_Customer_Letters/", "claim file"),
    ("27_Fax_Inbox/", "claim file"),
    ("28_Customer_Chats/", "claim file"),
    ("SIU_Case_Summaries", "SIU file"),
    ("Labour_Rate_Card", "labour card"),
    ("Addon_Covers_Wording", "add-on wording"),
    ("Policy_Wording", "wording"),
    ("Claims_Desk_SOP", "SOP"),
    ("Surveyor_Guidelines", "guideline"),
    ("Customer_FAQ", "FAQ"),
    ("Brochure", "brochure"),
    ("10_Circulars/", "circular"),
    ("11_Weekly_Bulletins/", "bulletin"),
    ("Approval_Emails", "email"),
    ("Call_Transcripts", "transcript"),
    ("Helpline_Recordings/", "transcript"),
    ("Grievance_Redressal", "grievance policy"),
    ("Motor_Claims_Manual", "manual"),
    ("Rate_Card", "rate table"),
    ("Rate_Tables", "rate table"),
    ("Network_Garages", "garage list"),
    ("Garage_Audit", "audit report"),
    ("IT_Service_Desk", "IT export"),
    ("29_Regional_Memos/", "memo"),
    ("Facilities_Notice", "notice"),
    ("README", "readme"),
]

_DATE = r"(\d{1,2}\s+[A-Z][a-z]+\s+\d{4})"
_DOC_DATE = re.compile(r"(?:Date:|Issued|Reviewed|Approved|last updated|week of|Draft of)\s+" + _DATE)
_EFFECTIVE = re.compile(r"\bEffective\s+" + _DATE)  # capital E: "Proposed effective date" is not a date in force
_WITH_EFFECT = re.compile(r"(?m)^\d+\.\s+With effect from\s+" + _DATE)
_LAPSES = re.compile(r"\blapses on\s+" + _DATE)
_WITHDRAWN = re.compile(r"\bCircular\s+(LS/CL/\d{4}/\d+)\b[^.]*?\bis withdrawn with effect from\s+" + _DATE)
_AUTHORITY = [
    re.compile(r"(?m)Owner:\s*([^·\n]+?)\s*(?:·|$)"),
    re.compile(r"(?m)^((?:[A-Z][a-z]+ )*Head(?: of [A-Z][a-z]+)?)(?:[,.][^\n]*)?\s*$"),  # the signature of a circular or memo
    re.compile(r"\b([A-Z][a-z]+ Committee)\b"),
]
_COMPANY = re.compile(r"\b([A-Z]\w+ (?:General|Health) Insurance Limited)\b")
# A password written into a document, such as "Password issued to ...: “value”". The value is dropped.
_PASSWORD = re.compile(r"(?i)(\bpassword\b[^:\n]{0,60}:\s*)(“[^”]*”|\"[^\"]*\"|[^\s.;,]+)")


# Status by the document's own header or its place in the data room (see search.STATUSES).
_UNDER_REVIEW = re.compile(r"(?i)\bunder review\b")
_DRAFT = re.compile(r"\b(DRAFT|Draft of)\b")
_IRRELEVANT = ("IT_Service_Desk", "Facilities_Notice")  # not about claims: IT tickets, the canteen and parking
_SUMMARY_TYPES = ("FAQ", "brochure")  # customer-facing summaries; the wording governs (manual 2.1)
_WORDING_VERSION = re.compile(r"\bVersion\s+(\d+)\b")
# A piece's own status (a tracked change, a superseded sheet, an endorsement) replaces the document's only
# while the document itself is in force or under review; an archived or other insurer's file stays as it is.
_OVERRIDABLE = ("in_force", "under_review")
# Document types split into clauses; the manual is numbered by section (7.3), the others by letter (F1).
_CLAUSE_TYPES = ("wording", "add-on wording", "guideline", "grievance policy", "other insurer", "manual")
SHEET_ROWS = 10  # data rows per spreadsheet chunk


class _Protected(Exception):
    pass


def load_text(path: Path) -> list[Chunk]:
    path = Path(path)
    loader = _LOADERS.get(path.suffix.lower())
    if loader is None:
        _report(path, "no text loader")
        return []
    try:
        pieces = [_piece(p) for p in loader(path)]
    except _Protected:
        _report(path, "protected")
        meta = doc_meta(path, "")
        meta["status"] = "restricted"
        return [Chunk(path.name, "whole file", f"{path.name}: this file is password-protected and was not read. "
                                                "Its content is restricted.", meta)]
    except Exception as e:  # any failure to read is a damaged file, never a crash
        _report(path, "damaged", type(e).__name__)
        return []
    if not pieces:
        _report(path, "no text layer")
        return []
    withheld = [(locator, withhold_password(text), extra) for locator, text, extra in pieces]
    if withheld != pieces:
        _report(path, "password withheld")  # the cache is committed and must hold no password
        pieces = withheld
    meta = doc_meta(path, "\n".join(text for _, text, _ in pieces))
    if path.suffix.lower() == ".pdf" and meta["doc_type"] in _CLAUSE_TYPES:
        pieces = split_clauses(pieces, numbered=meta["doc_type"] == "manual") or pieces
    return [Chunk(path.name, locator, text, _piece_meta(meta, extra)) for locator, text, extra in pieces]


def _piece(p: tuple) -> tuple[str, str, dict]:
    return (p[0], p[1], p[2] if len(p) > 2 else {})


def _piece_meta(meta: dict, extra: dict) -> dict:
    out = dict(meta)
    for key, value in extra.items():
        if key == "status" and meta["status"] not in _OVERRIDABLE:
            continue
        out[key] = value
    return out


def withhold_password(text: str) -> str:
    """The text with any password written into it replaced by "[password withheld]"."""
    return _PASSWORD.sub(r"\1[password withheld]", text)


def apply_withdrawals(chunks: list[Chunk]) -> None:
    """Set effective_to on every chunk of a circular that a later circular withdraws, to the date the
    withdrawal takes effect. The withdrawn circular is matched by its number in the file name."""
    ends = {}
    for chunk in chunks:
        if chunk.meta.get("doc_type") == "circular":
            for m in _WITHDRAWN.finditer(" ".join(chunk.text.split())):
                ends[m.group(1).replace("/", "-")] = _date(re.compile(_DATE), m.group(2))
    for chunk in chunks:
        for number, end in ends.items():
            if number in chunk.source and end and chunk.meta.get("effective_to") is None:
                chunk.meta["effective_to"] = end


def doc_meta(path: Path, text: str) -> dict:
    """Metadata from the document's own header where stated, otherwise from its folder and file name.

    Dates are ISO strings, or None when the document does not state them. doc_date is the date the
    document says it was issued, reviewed, approved or updated; it is not taken as an effective date.
    """
    head = text[:1500]
    flat = " ".join(head.split())
    doc_date = _date(_DOC_DATE, head)
    effective_from = _date(_EFFECTIVE, head) or _date(_WITH_EFFECT, head)
    if effective_from is None and "on or after its date" in flat:
        effective_from = doc_date
    doc_type = next((t for key, t in DOC_TYPES if key in path.as_posix()), "other")
    meta = {
        "doc_type": doc_type,
        "status": _status(path, head, doc_type),
        "effective_from": effective_from,
        "effective_to": _date(_LAPSES, head),
        "region": _region(head),
        "authority": _authority(head, flat),
        "doc_date": doc_date,
    }
    if doc_type == "wording":
        m = _WORDING_VERSION.search(head)
        meta["wording_version"] = f"v{m.group(1)}" if m else None
    return meta


def _status(path: Path, head: str, doc_type: str) -> str:
    posix = path.as_posix()
    if "_archive" in path.parts:
        return "draft" if _DRAFT.search(head[:400]) else "archived"
    if "21_Other_Insurers/" in posix:
        return "other_insurer"
    if _UNDER_REVIEW.search(head[:400]):
        return "under_review"
    if _DRAFT.search(head[:300]):
        return "draft"
    if any(key in posix for key in _IRRELEVANT):
        return "irrelevant"
    if doc_type in _SUMMARY_TYPES:
        return "summary"
    if doc_type == "SIU file":
        return "restricted"
    return "in_force"


def _date(pattern: re.Pattern, text: str) -> str | None:
    m = pattern.search(text)
    try:
        return datetime.strptime(" ".join(m.group(1).split()), "%d %B %Y").date().isoformat() if m else None
    except ValueError:  # "Date: 5 Smarch 2026" is not a date; load_text must not raise on it
        return None


def _authority(head: str, flat: str) -> str | None:
    """The named issuer (owner, signatory, committee), else the issuing company."""
    for pattern in _AUTHORITY:
        if m := pattern.search(head):
            return m.group(1).strip()
    m = _COMPANY.search(flat)  # the company name can wrap across lines
    return m.group(1) if m else None


def _region(head: str) -> str | None:
    addressed = " ".join(re.findall(r"(?m)^(?:To|Subject):.*$", head))
    if m := re.search(r"Region\s+([A-Z][a-z]+-\d+)", addressed):
        return m.group(1)
    if m := re.search(r"(?m)^To: Claims staff in (.+)$", head):
        return m.group(1).strip()
    return None


# ---------------------------------------------------------------- clause splitter (pypdf text)

_LETTER_CLAUSE = re.compile(r"^([A-Z]\d{1,2}[A-Z]?)\s+(\S.*)$")  # F1, C4A, S2
_NUMBER_CLAUSE = re.compile(r"^(\d{1,2}\.\d{1,2})\s{2,}(\S.*)$")  # 7.3, written with two spaces after it
_HEADING = re.compile(r"^(Part [A-Z])\.\s.+$|^(Section [A-Z]):\s.+$|^.+ add-on \(code ([A-Z]+)\)$"
                      r"|^(\d{1,2})\.\s[A-Z][^.]{0,60}$")
_BLOCK = re.compile(r"^((?:Schedule|Annexure) [A-Z]):")
_FOOTNOTE = "†"
_NOTICE = re.compile(r"Fictional document created|is not a real company|^Page \d+ of \d+$")
_RUNNING = "LaneSure General Insurance Limited"  # the running footer starts so, just above the notice
_CLAUSE_END = (".", ":", ";", ")", "%", "†")


def _clean_lines(pages: list[tuple[str, str, dict]]) -> list[tuple[int, str]]:
    """(page, line) for every line that is not a page footer or the fictional-document notice."""
    out = []
    for locator, text, extra in pages:
        page = extra.get("page") or int(re.search(r"\d+", locator).group(0))
        lines = []
        for line in (raw.strip() for raw in text.splitlines()):
            if not line:
                continue
            if _NOTICE.search(line):
                if lines and lines[-1].startswith(_RUNNING) and "·" not in lines[-1]:
                    lines.pop()
                continue
            lines.append(line)
        out += [(page, line) for line in lines]
    return out


def _label(lines: list[str]) -> str:
    """The document's name for a chunk heading: its first line, with the second when that is a short title."""
    first = lines[0]
    second = lines[1] if len(lines) > 1 else ""
    if len(first) < 40 and second and len(second) <= 60 and "·" not in second and not _starts(second):
        return f"{first} · {second}"
    return first


def _starts(line: str) -> bool:
    return bool(_LETTER_CLAUSE.match(line) or _NUMBER_CLAUSE.match(line) or _HEADING.match(line) or _BLOCK.match(line))


def split_clauses(pages: list[tuple[str, str, dict]], numbered: bool = False) -> list[tuple[str, str, dict]]:
    """One piece per clause (or section), schedule and annexure part, from pypdf page text.

    Each piece's text is "<document label> · <section heading>" then the clause as written, starting with its
    number; its locator is "page N, clause F1" or "page N, section 7.3" (the page where it starts). A line that
    starts like a clause is taken as one only after a line that ends a sentence, so a wrapped reference such
    as "C7 applies" stays in its clause. Returns [] when the text has no clauses (the caller keeps the pages).
    """
    lines = _clean_lines(pages)
    if not lines:
        return []
    label = _label([line for _, line in lines])
    clause = _NUMBER_CLAUSE if numbered else _LETTER_CLAUSE
    kind = "section" if numbered else "clause"
    items, cur, heading, in_block = [], None, "", False

    def start(item):
        nonlocal cur
        if cur is not None:
            items.append(cur)
        cur = item

    start({"id": "title", "page": lines[0][0], "heading": "", "lines": [], "kind": "title"})
    prev = None
    for page, line in lines:
        block = _BLOCK.match(line)
        head = _HEADING.match(line) if not clause.match(line) else None
        m = clause.match(line)
        if block:
            in_block = True
            start({"id": block.group(1), "page": page, "heading": "", "lines": [line], "kind": "block"})
        elif head and (not in_block or not head.group(4)):
            in_block = False
            heading = line
            name = next(g for g in head.groups() if g)
            short = f"section {name}" if head.group(4) else (f"{name} add-on" if head.group(3) else name)
            start({"id": short, "page": page, "heading": heading, "lines": [], "kind": "heading"})
        elif line.startswith(_FOOTNOTE) and not in_block:
            start({"id": _FOOTNOTE, "page": page, "heading": "", "lines": [line], "kind": "footnote"})
        elif m and not in_block and (prev is None or cur["kind"] in ("title", "heading") or prev.endswith(_CLAUSE_END)):
            start({"id": m.group(1), "page": page, "heading": heading, "lines": [f"{m.group(1)} {m.group(2)}"],
                   "kind": kind})
        else:
            cur["lines"].append(line)
        prev = line
    items.append(cur)
    if not any(i["kind"] in (kind, "block") for i in items):
        return []
    return _assemble(items, label)


def _join(lines: list[str]) -> str:
    """Wrapped lines joined into one paragraph; a word broken after a hyphen ("own-" "damage") is rejoined."""
    out = ""
    for line in lines:
        if out.endswith("-") and line[:1].islower():
            out += line
        else:
            out += (" " if out else "") + line
    return out


def _assemble(items: list[dict], label: str) -> list[tuple[str, str, dict]]:
    pieces, seen = [], set()
    for item in items:
        if not item["lines"]:
            continue
        if item["kind"] == "footnote":  # attach to the clause that carries the footnote mark
            target = next((p for p in reversed(pieces) if _FOOTNOTE in p[1]), None)
            if target is not None:
                pieces[pieces.index(target)] = (target[0], f"{target[1]} Footnote: {_join(item['lines'])}", target[2])
                continue
        if item["kind"] == "block":
            pieces += _block_pieces(item, label)
            continue
        if item["kind"] == "title":
            pieces.append((f"page {item['page']}, title", "\n".join(item["lines"]), {"page": item["page"]}))
            continue
        body = _join(item["lines"])
        if (item["id"], body) in seen:  # a page that repeats earlier clauses word for word
            continue
        seen.add((item["id"], body))
        title = f"{label} · {item['heading']}" if item["heading"] else label
        locator = f"page {item['page']}, {item['kind']} {item['id']}" if item["kind"] in ("clause", "section") \
            else f"page {item['page']}, {item['id']}"
        extra = {"page": item["page"]}
        if item["kind"] in ("clause", "section"):
            extra["clause"] = item["id"]
        pieces.append((locator, f"{title}\n{body}", extra))
    return pieces


def _block_pieces(item: dict, label: str) -> list[tuple[str, str, dict]]:
    """A schedule or annexure. Annexure B and D are split by situation and question, Annexure C by
    endorsement; any other block is one piece that keeps its table rows on separate lines."""
    name, page, lines = item["id"], item["page"], item["lines"]
    extra = {"page": page, "clause": name}
    if name == "Annexure C" and any(re.fullmatch(r"E-\s*\d*", line) or line.startswith("E-") for line in lines):
        return _endorsements(lines, label, page)
    split_at = {"Annexure B": re.compile(r"^Situation [A-Z]$"), "Annexure D": re.compile(r"^Q\. ")}.get(name)
    if split_at is None:
        return [(f"page {page}, {name}", f"{label}\n" + "\n".join(lines), extra)]
    title, parts = lines[0], []
    for line in lines[1:]:
        if split_at.match(line) or not parts:
            parts.append([line])
        else:
            parts[-1].append(line)
    out = []
    for n, part in enumerate(parts, 1):
        sub = part[0] if name == "Annexure B" else f"question {n}"
        out.append((f"page {page}, {name}, {sub}", f"{label} · {title}\n{_join(part)}", dict(extra)))
    return out


_ENDORSEMENT = re.compile(r"\bE-\s*(\d{2})\b")
_AMENDS = re.compile(r"\s*(\d{1,2}\.\d{1,2}|Annexure\s+[A-Z])\s+(.*)$")
_DATE_IN = re.compile(r"(?<!\d)(\d{1,2}\s+(?:January|February|March|April|May|June|July|August|September"
                      r"|October|November|December)\s+\d{4})")


def _endorsements(lines: list[str], label: str, page: int) -> list[tuple[str, str, dict]]:
    """Annexure C, the register of endorsements: the annexure's rule, then one piece per endorsement with its
    own status (Approved: in_force; Withdrawn: superseded, ending on the withdrawal date; Proposed: proposed)."""
    title = lines[0]
    flat = " ".join(lines[1:])
    intro, _, table = flat.partition("No. Amends Change Effective Status")
    out = [(f"page {page}, Annexure C", f"{label}\n{title}\n{intro.strip()}", {"page": page, "clause": "Annexure C"})]
    parts = _ENDORSEMENT.split(table)
    for number, body in zip(parts[1::2], parts[2::2]):
        number = f"E-{number}"
        m = _AMENDS.match(body)
        amends, rest = (" ".join(m.group(1).split()), m.group(2)) if m else (None, body.strip())
        d = _DATE_IN.search(rest)
        change = (rest[:d.start()] if d else rest).strip()
        effective = _date(re.compile(r"(.+)"), d.group(1)) if d else None
        state = rest[d.end():].strip() if d else ""
        low = state.lower()
        if low.startswith("approved"):
            status, ends = "in_force", None
        elif low.startswith("withdrawn"):
            withdrawn = _DATE_IN.search(state)
            status, ends = "superseded", _date(re.compile(r"(.+)"), withdrawn.group(1)) if withdrawn else None
        else:
            status, ends = "proposed", None
        target = f"section {amends}" if amends and amends[0].isdigit() else amends
        change += "" if change.endswith((".", ":", ";")) else "."
        text = (f"{label} · {title}\nEndorsement {number} amends {target}: {change} "
                f"Effective {d.group(1) if d else 'date not stated'}. Status: {state or 'not stated'}.")
        out.append((f"page {page}, Annexure C endorsement {number}", text,
                    {"page": page, "clause": number, "endorsement": number, "amends": amends, "status": status,
                     "effective_from": effective, "effective_to": ends}))
    return out


# ---------------------------------------------------------------- loaders

def _pdf(path: Path) -> list[tuple[str, str, dict]]:
    reader = PdfReader(path)
    if reader.is_encrypted:
        raise _Protected
    pages = ((i, (page.extract_text() or "").strip()) for i, page in enumerate(reader.pages, 1))
    return [(f"page {i}", t, {"page": i}) for i, t in pages if t]


def _md(path: Path) -> list[tuple[str, str]]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")) if p.strip()]
    return [(f"para {i}", p) for i, p in enumerate(paras, 1)]


_SOP_HEADING = re.compile(r"^(\d{1,2})\.\s+(\S.{0,58})$")


def _docx(path: Path) -> list[tuple[str, str, dict]]:
    """One piece per numbered section ("section 6"), as the document stands without its tracked changes
    (manual 2.4: deletions stay, insertions go), each starting with the document label and the section
    heading. Each paragraph with tracked changes also gives a "proposed" piece. A document with no numbered
    sections gives one piece per paragraph."""
    paras = [v for v in (_para_versions(p) for p in docx.Document(str(path)).paragraphs) if v[0] or v[1]]
    if not any(_SOP_HEADING.match(stands) and not stands.endswith(".") for stands, _, _ in paras):
        return [(f"para {i}", stands) for i, (stands, _, _) in enumerate(paras, 1) if stands]
    version = next((m.group(0) for s, _, _ in paras[:3] if (m := re.search(r"Version [\d.]+", s))), "")
    label = paras[0][0] + (f", {version}" if version else "")
    sections, title = [], []
    for stands, proposed, changes in paras:
        m = _SOP_HEADING.match(stands)
        if m and not stands.endswith("."):
            sections.append({"n": m.group(1), "heading": stands, "paras": []})
        elif sections:
            sections[-1]["paras"].append((stands, proposed, changes))
        else:
            title.append(stands)
    pieces = [("title", "\n".join(title), {})] if title else []
    for sec in sections:
        body = "\n".join(s for s, _, _ in sec["paras"] if s)
        if body:
            pieces.append((f"section {sec['n']}", f"{label} · {sec['heading']}\n{body}", {"clause": sec["n"]}))
    for sec in sections:
        changed = [(s, p, c) for s, p, c in sec["paras"] if c]
        for n, (_, proposed, changes) in enumerate(changed, 1):
            what = "; ".join(f"{kind} \"{t}\"" for kind, t in changes)
            locator = f"section {sec['n']}, tracked change" + (f" {n}" if len(changed) > 1 else "")
            pieces.append((locator, f"{label} · {sec['heading']}\nProposed tracked change, not accepted, so of no "
                                    f"effect until the document is reissued (manual 2.4): {what}.\n"
                                    f"Proposed text: {proposed}", {"clause": sec["n"], "status": "proposed"}))
    return pieces


def _para_versions(p) -> tuple[str, str, list[tuple[str, str]]]:
    """(the paragraph as it stands, the paragraph with its tracked changes accepted, the changes).
    python-docx alone drops both sides of a tracked change, so the runs are read here."""
    def runs(el):
        return "".join(Run(r, p).text for r in el.iter(qn("w:r")))

    stands, proposed, changes = [], [], []
    for child in p._p:
        if child.tag == qn("w:r"):
            t = Run(child, p).text
            stands.append(t)
            proposed.append(t)
        elif child.tag == qn("w:hyperlink"):
            t = runs(child)
            stands.append(t)
            proposed.append(t)
        elif child.tag == qn("w:ins"):
            t = runs(child)
            proposed.append(t)
            changes.append(("insertion", t))
        elif child.tag == qn("w:del"):
            t = "".join(d.text or "" for d in child.iter(qn("w:delText")))
            stands.append(t)
            changes.append(("deletion", t))
    return "".join(stands).strip(), "".join(proposed).strip(), changes


def _csv(path: Path) -> list[tuple[str, str]]:
    raw = path.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("cp1252")
    header = text.split("\n", 1)[0]
    delimiter = ";" if header.count(";") > header.count(",") else ","
    rows = csv.DictReader(io.StringIO(text, newline=""), delimiter=delimiter)
    out = []
    for i, row in enumerate(rows, 1):
        line = "; ".join(f"{k}: {v.strip()}" for k, v in row.items() if k and isinstance(v, str) and v.strip())
        if line:
            out.append((f"row {i}", line))
    return out


# ---------------------------------------------------------------- spreadsheets

def sheet_values(path: Path) -> dict[str, dict[str, object]]:
    """{sheet: {cell: value}} for every sheet, hidden ones included. A formula cell holds its cached value
    where the file saved one that agrees with the formula, else the value recomputed from the formula."""
    return _workbook(Path(path))[0]


def _workbook(path: Path) -> tuple[dict[str, dict[str, object]], list[tuple[str, str, object, object]], dict]:
    """(values, [(sheet, cell, cached, recomputed)] where they differ, {sheet: sheet_state})."""
    formulas = openpyxl.load_workbook(path, data_only=False)
    cached = openpyxl.load_workbook(path, data_only=True)
    raw = {ws.title: {c.coordinate: c.value for row in ws.iter_rows() for c in row} for ws in formulas.worksheets}
    saved = {ws.title: {c.coordinate: c.value for row in ws.iter_rows() for c in row} for ws in cached.worksheets}
    values = {sheet: dict(cells) for sheet, cells in saved.items()}
    differs = []
    for sheet, cells in raw.items():
        for cell, value in cells.items():
            if isinstance(value, str) and value.startswith("="):
                computed = _formula(value, sheet, raw, {})
                if computed is not None and computed != saved[sheet].get(cell):
                    differs.append((sheet, cell, saved[sheet].get(cell), computed))
                values[sheet][cell] = computed if computed is not None else saved[sheet].get(cell)
    return values, differs, {ws.title: ws.sheet_state for ws in formulas.worksheets}


_TOKEN = re.compile(r"\s*(?:(?P<num>\d+(?:\.\d+)?)|(?P<ref>(?:(?:'[^']+'|[A-Za-z_]\w*)!)?\$?[A-Z]{1,3}\$?\d+)"
                    r"|(?P<func>[A-Z]+)\(|(?P<op>[-+*/(),]))")
_FUNCTIONS = {"ROUND", "MIN", "MAX", "SUM", "ABS"}


def _formula(formula: str, sheet: str, raw: dict, seen: dict) -> float | int | None:
    """The value of a simple Excel formula: numbers, cell references (on any sheet), + - * /, brackets and
    ROUND, MIN, MAX, SUM and ABS over single cells. None for anything else, never a guess."""
    try:
        tokens, pos, src = [], 0, formula[1:]
        while pos < len(src):
            m = _TOKEN.match(src, pos)
            if not m or m.end() == pos:
                return None
            pos = m.end()
            kind = m.lastgroup
            tokens.append((kind, m.group(kind)))
        value, rest = _expr(tokens, sheet, raw, seen)
        return None if rest else value
    except (ValueError, KeyError, ZeroDivisionError, TypeError, IndexError, RecursionError):
        return None


def _expr(tokens, sheet, raw, seen):
    value, tokens = _term(tokens, sheet, raw, seen)
    while tokens and tokens[0] in (("op", "+"), ("op", "-")):
        op, (right, tokens) = tokens[0][1], _term(tokens[1:], sheet, raw, seen)
        value = value + right if op == "+" else value - right
    return value, tokens


def _term(tokens, sheet, raw, seen):
    value, tokens = _factor(tokens, sheet, raw, seen)
    while tokens and tokens[0] in (("op", "*"), ("op", "/")):
        op, (right, tokens) = tokens[0][1], _factor(tokens[1:], sheet, raw, seen)
        value = value * right if op == "*" else value / right
    return value, tokens


def _factor(tokens, sheet, raw, seen):
    kind, text = tokens[0]
    if (kind, text) == ("op", "-"):
        value, rest = _factor(tokens[1:], sheet, raw, seen)
        return -value, rest
    if kind == "num":
        return (float(text) if "." in text else int(text)), tokens[1:]
    if kind == "ref":
        return _cell(text, sheet, raw, seen), tokens[1:]
    if (kind, text) == ("op", "("):
        value, rest = _expr(tokens[1:], sheet, raw, seen)
        if rest[0] != ("op", ")"):
            raise ValueError("unclosed bracket")
        return value, rest[1:]
    if kind == "func" and text in _FUNCTIONS:
        args, rest = [], tokens[1:]
        while True:
            value, rest = _expr(rest, sheet, raw, seen)
            args.append(value)
            if rest[0] == ("op", ","):
                rest = rest[1:]
            elif rest[0] == ("op", ")"):
                return _call(text, args), rest[1:]
            else:
                raise ValueError("bad arguments")
    raise ValueError(f"unsupported formula part {text}")


def _call(name: str, args: list):
    if name == "ROUND":  # Excel rounds half away from zero, not to even
        digits = int(args[1]) if len(args) > 1 else 0
        q = Decimal(repr(args[0])).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)
        return int(q) if digits <= 0 else float(q)
    if name == "ABS":
        return abs(args[0])
    return {"MIN": min, "MAX": max, "SUM": sum}[name](args)


def _cell(ref: str, sheet: str, raw: dict, seen: dict):
    target, _, cell = ref.rpartition("!")
    target = target.strip("'") or sheet
    cell = cell.replace("$", "")
    key = (target, cell)
    if key in seen:
        if seen[key] is None:
            raise RecursionError("circular reference")
        return seen[key]
    seen[key] = None
    value = raw[target].get(cell)
    if isinstance(value, str) and value.startswith("="):
        value = _formula(value, target, raw, seen)
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        raise TypeError(f"{target}!{cell} is not a number")
    seen[key] = value
    return value


def _show(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, (datetime, date)):
        return value.isoformat()[:10]
    return str(value)


def _xlsx(path: Path) -> list[tuple[str, str, dict]]:
    """One piece per group of SHEET_ROWS data rows of every sheet, hidden and very hidden sheets included.
    Each piece repeats the sheet's title rows and header row. A formula value that the file did not cache,
    or cached differently, is recomputed and the cell is recorded in the ingest report."""
    values, differs, states = _workbook(path)
    for sheet, cell, saved, computed in differs:
        _report(path, "formula recomputed", f"{sheet}!{cell}: cached {saved}, recomputed {_show(computed)}")
    book = openpyxl.load_workbook(path, read_only=False, data_only=True)
    pieces = []
    for ws in book.worksheets:
        cells = values[ws.title]
        rows = []
        for r in range(1, ws.max_row + 1):
            row = [_show(cells.get(f"{openpyxl.utils.get_column_letter(c)}{r}")) for c in range(1, ws.max_column + 1)]
            while row and not row[-1]:
                row.pop()
            if row:
                rows.append((r, row))
        if not rows:
            continue
        header = next((i for i, (_, row) in enumerate(rows) if sum(1 for v in row if v) >= 2), 0)
        lead = [" | ".join(row) for _, row in rows[:header + 1]]
        data = rows[header + 1:] or rows[header:header + 1]
        state = ws.sheet_state
        note = {"hidden": " (hidden sheet)", "veryHidden": " (very hidden sheet)"}.get(state, "")
        extra = {"sheet": ws.title, "sheet_state": state}
        if state == "veryHidden" or "superseded" in ws.title.lower():
            extra["status"] = "superseded"
        for i in range(0, len(data), SHEET_ROWS):
            group = data[i:i + SHEET_ROWS]
            first, last = group[0][0], group[-1][0]
            body = "\n".join(" | ".join(row) for _, row in group)
            text = f"{path.name} · sheet {ws.title}{note}\n" + "\n".join(lead) + f"\n{body}"
            pieces.append((f"sheet {ws.title}, rows {first}-{last}", text, dict(extra, rows=f"{first}-{last}")))
    return pieces


_LOADERS = {".pdf": _pdf, ".md": _md, ".docx": _docx, ".csv": _csv, ".xlsx": _xlsx}


def _report(path: Path, reason: str, detail: str | None = None) -> None:
    """Append one entry, one line per entry, to the ingest report. Never raises."""
    try:
        entries = json.loads(REPORT_PATH.read_text(encoding="utf-8")) if REPORT_PATH.exists() else []
    except (OSError, ValueError):
        entries = []
    entry = {"file": path.name, "reason": reason}
    if detail:
        entry["detail"] = detail
    entries.append(entry)
    try:
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        lines = ",\n".join(json.dumps(e, ensure_ascii=False) for e in entries)
        REPORT_PATH.write_text(f"[\n{lines}\n]\n", encoding="utf-8")
    except OSError:
        pass
