"""Loaders for files with a text layer: PDF, Markdown, DOCX and CSV.

load_text never raises. A damaged, protected or unreadable file returns [] and is recorded in
app/cache/ingest_report.json. Text that addresses an AI assistant is kept as data, never acted on.
"""
import csv
import io
import json
import re
from datetime import datetime
from pathlib import Path

import docx
from docx.oxml.ns import qn
from docx.text.run import Run
from pypdf import PdfReader

from config import APP_DIR
from ingest import Chunk

REPORT_PATH = APP_DIR / "cache" / "ingest_report.json"

# (substring of the path, doc_type); the first match wins, so other insurers come before wording
DOC_TYPES = [
    ("21_Other_Insurers/", "other insurer"),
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
    ("SIU_Case_Summaries", "restricted"),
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


class _Protected(Exception):
    pass


def load_text(path: Path) -> list[Chunk]:
    path = Path(path)
    loader = _LOADERS.get(path.suffix.lower())
    if loader is None:
        _report(path, "no text loader")
        return []
    try:
        pieces = loader(path)
    except _Protected:
        _report(path, "protected")
        return []
    except Exception as e:  # any failure to read is a damaged file, never a crash
        _report(path, "damaged", type(e).__name__)
        return []
    if not pieces:
        _report(path, "no text layer")
        return []
    withheld = [(locator, withhold_password(text)) for locator, text in pieces]
    if withheld != pieces:
        _report(path, "password withheld")  # the cache is committed and must hold no password
        pieces = withheld
    meta = doc_meta(path, "\n".join(text for _, text in pieces))
    return [Chunk(path.name, locator, text, dict(meta)) for locator, text in pieces]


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
    if "_archive" in path.parts:
        status = "archive"
    elif re.search(r"\b(DRAFT|Draft of|under review)\b", head[:300]):
        status = "draft"
    else:
        status = "in force"
    return {
        "doc_type": next((t for key, t in DOC_TYPES if key in path.as_posix()), "other"),
        "status": status,
        "effective_from": effective_from,
        "effective_to": _date(_LAPSES, head),
        "region": _region(head),
        "authority": _authority(head, flat),
        "doc_date": doc_date,
    }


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


def _pdf(path: Path) -> list[tuple[str, str]]:
    reader = PdfReader(path)
    if reader.is_encrypted:
        raise _Protected
    pages = ((i, (page.extract_text() or "").strip()) for i, page in enumerate(reader.pages, 1))
    return [(f"page {i}", t) for i, t in pages if t]


def _md(path: Path) -> list[tuple[str, str]]:
    paras = [p.strip() for p in re.split(r"\n\s*\n", path.read_text(encoding="utf-8")) if p.strip()]
    return [(f"para {i}", p) for i, p in enumerate(paras, 1)]


def _docx(path: Path) -> list[tuple[str, str]]:
    paras = [t for t in (_para_text(p) for p in docx.Document(str(path)).paragraphs) if t]
    return [(f"para {i}", t) for i, t in enumerate(paras, 1)]


def _para_text(p) -> str:
    """Paragraph text with tracked changes kept visible. python-docx alone drops both sides of a change."""
    def runs(el):
        return "".join(Run(r, p).text for r in el.iter(qn("w:r")))

    out = []
    for child in p._p:
        if child.tag in (qn("w:r"), qn("w:hyperlink")):
            out.append(runs(child) if child.tag == qn("w:hyperlink") else Run(child, p).text)
        elif child.tag == qn("w:ins"):
            out.append(f"[insertion not accepted: {runs(child)}]")
        elif child.tag == qn("w:del"):
            out.append(f"[deletion not accepted: {''.join(t.text or '' for t in child.iter(qn('w:delText')))}]")
    return "".join(out).strip()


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


_LOADERS = {".pdf": _pdf, ".md": _md, ".docx": _docx, ".csv": _csv}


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
