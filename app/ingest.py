"""Reads LaneSure's data room into clause chunks with metadata, and parses the rules the desk applies.

Everything here is derived from the files in DATA_DIR at startup, so a changed data room changes the answers.
Files without a usable text layer (scans, photos, screenshots, audio) are read from app/media_cache.json,
keyed by the SHA-256 of the file; a file whose hash is not in the cache is treated as unreadable.

Each chunk carries: file, locator (clause / section / paragraph / sheet), doc_type, version, effective dates,
status (in_force, draft, archived, proposed, under_review, other_insurer, superseded, unreadable, irrelevant),
region and authority rank (lower wins, as manual section 2 orders them).
"""
from __future__ import annotations

import csv
import datetime as dt
import glob
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import zipfile

APP_DIR = os.path.dirname(os.path.abspath(__file__))
MEDIA_CACHE = os.path.join(APP_DIR, "media_cache.json")
LOCAL_MEDIA_CACHE = os.path.join(APP_DIR, "media_cache.local.json")  # audio transcribed on this machine
TODAY = dt.date.fromisoformat(os.environ.get("SCENARIO_DATE", "2026-12-18"))  # the scenario date (hackathon/DATA.md); SCENARIO_DATE overrides

MONTHS = {m: i for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july", "august",
                                      "september", "october", "november", "december"], 1)}
DATE_RE = r"(\d{1,2})\s+(January|February|March|April|May|June|July|August|September|October|November|December)\s+(\d{4})"
MONEY_RE = r"(?:₹|Rs\.?|INR)\s*([\d,]+)"

# Authority rank: the governing wording wins, then circulars in force, then the manual, the SOP, bulletins,
# and last the customer-facing summaries (manual 2.1, 2.2, 2.9).
AUTHORITY = {"wording": 1, "addon_wording": 1, "circular": 2, "regional_memo": 2, "rate_addendum": 2, "manual": 3,
             "sop": 4, "guideline": 4, "grievance_policy": 3, "rate_table": 4, "labour_card": 4, "garage_register": 4,
             "bulletin": 5, "transcript": 6, "email": 6, "claim_file": 6, "faq": 9, "brochure": 9, "other": 9}


def parse_date(text: str) -> dt.date | None:
    m = re.search(DATE_RE, text or "", re.I)
    return dt.date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))) if m else None


def all_dates(text: str) -> list[dt.date]:
    return [dt.date(int(y), MONTHS[mo.lower()], int(d)) for d, mo, y in re.findall(DATE_RE, text or "", re.I)]


def money(s: str) -> int:
    return int(s.replace(",", ""))


def sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 16), b""):
            h.update(block)
    return h.hexdigest()


# ---------------------------------------------------------------- loaders

def pdf_text(path: str, layout: bool = True) -> str:
    """pdftotext keeps table columns; pypdf is the fallback. A damaged file returns ''."""
    if shutil.which("pdftotext"):
        try:
            out = subprocess.run(["pdftotext"] + (["-layout"] if layout else []) + [path, "-"],
                                 capture_output=True, timeout=60)
            if out.returncode == 0:
                return out.stdout.decode("utf-8", "replace")
        except Exception:
            pass
    try:
        from pypdf import PdfReader
        r = PdfReader(path, strict=False)
        if r.is_encrypted:
            return ""
        if layout:  # pure-Python fallback that keeps table columns, so the rules parse without poppler installed
            try:
                return "\n".join((p.extract_text(extraction_mode="layout") or "") for p in r.pages)
            except TypeError:  # older pypdf without layout mode
                pass
        return "\n".join((p.extract_text() or "") for p in r.pages)
    except Exception:
        return ""


def pdf_is_encrypted(path: str) -> bool:
    try:
        from pypdf import PdfReader
        return PdfReader(path, strict=False).is_encrypted
    except Exception:
        return False


def docx_text(path: str) -> tuple[str, list[dict]]:
    """Text of a Word file as it stands without its tracked changes (manual 2.4): deletions stay, insertions go.
    Returns the text and the list of tracked changes, kept apart as proposals."""
    xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8")
    changes = []
    paras = []
    for p in re.findall(r"<w:p[ >].*?</w:p>", xml, re.S):
        def ins(m):
            changes.append({"type": "insertion", "text": "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", m.group(1)))})
            return ""
        def dele(m):
            t = "".join(re.findall(r"<w:delText[^>]*>([^<]*)</w:delText>", m.group(1)))
            changes.append({"type": "deletion", "text": t})
            return f"<w:t>{t}</w:t>"
        p = re.sub(r"<w:ins [^>]*>(.*?)</w:ins>", ins, p, flags=re.S)
        p = re.sub(r"<w:del [^>]*>(.*?)</w:del>", dele, p, flags=re.S)
        t = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p))
        if t.strip():
            paras.append(t.strip())
    return "\n".join(paras), changes


def read_csv_any(path: str) -> list[dict]:
    raw = open(path, "rb").read()
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    dialect = csv.Sniffer().sniff(text.splitlines()[0]) if text else csv.excel
    return list(csv.DictReader(io.StringIO(text), dialect=dialect))


def load_media_cache() -> dict:
    cache = {}
    for p in (MEDIA_CACHE, LOCAL_MEDIA_CACHE):
        if os.path.exists(p):
            cache.update({k: v for k, v in json.load(open(p, encoding="utf-8")).items() if not k.startswith("_")})
    return cache


def transcribe_audio(path: str) -> str | None:
    """Sarvam Saaras v4 (preferred) or Whisper on Groq, used once per file and cached in media_cache.local.json by hash."""
    if os.environ.get("SARVAM_API_KEY") and path.lower().endswith(".wav"):
        try:
            import voice
            text = voice.transcribe_long_wav(path)
            if text:
                return text
        except Exception as e:
            print(f"Sarvam transcription failed for {os.path.basename(path)}: {type(e).__name__}")
    key = os.environ.get("GROQ_API_KEY")
    if not key:
        return None
    try:
        import httpx
        with open(path, "rb") as f:
            r = httpx.post("https://api.groq.com/openai/v1/audio/transcriptions", timeout=120,
                           headers={"Authorization": f"Bearer {key}"},
                           data={"model": os.environ.get("WHISPER_MODEL", "whisper-large-v3-turbo"), "language": "en"},
                           files={"file": (os.path.basename(path), f, "audio/wav")})
        r.raise_for_status()
        return r.json().get("text")
    except Exception as e:
        print(f"audio transcription failed for {os.path.basename(path)}: {type(e).__name__}")
        return None


# ---------------------------------------------------------------- chunking

CLAUSE_START = re.compile(r"^\s{0,4}([A-Z]\d{1,2}[A-Z]?)\s{2,}(\S.*)$")
SECTION_START = re.compile(r"^\s{0,4}(\d{1,2}\.\d{1,2})\s{2,}(\S.*)$")
FOOTER = re.compile(r"Fictional document created|not a real company|^\s*LaneSure General Insurance Limited\s{3,}|Page \d+ of \d+")


def clean_lines(text: str) -> list[str]:
    return [l.rstrip() for l in text.splitlines() if l.strip() and not FOOTER.search(l)]


def split_clauses(text: str, pattern=CLAUSE_START, heading_re=r"^\s*(Part [A-Z]\.|Schedule [A-Z]|Section [A-Z]|Annexure [A-Z])"):
    """Splits a wording or manual into numbered clauses. Schedules and annexures become their own chunks."""
    chunks, cur_id, cur, block = [], None, [], None
    heading = ""
    section_heading = re.compile(r"^\s{0,3}(Part [A-Z]\.\s.*|[A-Z][\w ,\-]+ add-on \(code [A-Z]+\)|\d{1,2}\. [A-Z][A-Za-z ,\-]+)\s*$")
    for line in clean_lines(text):
        sh = section_heading.match(line)
        if sh and not pattern.match(line):
            # a section heading labels the clauses under it ("Engine Protect add-on (code EP)", "Part F. Claims procedure")
            if cur_id:
                chunks.append((cur_id, " ".join(cur)))
                cur_id, cur = None, []
            heading = sh.group(1).strip()
            block = None
            continue
        h = re.match(heading_re, line)
        if h and ("Schedule" in h.group(1) or "Annexure" in h.group(1)):
            if cur_id:
                chunks.append((cur_id, " ".join(cur)))
            block = re.match(r"\s*((?:Schedule|Annexure) [A-Z])", line).group(1)
            cur_id, cur = block, [line.strip()]
            continue
        m = pattern.match(line)
        if m and not (block and block.startswith("Schedule")):
            if cur_id:
                chunks.append((cur_id, " ".join(cur)))
            cur_id, cur, block = m.group(1), ([f"[{heading}]"] if heading else []) + [m.group(2).strip()], None if not block or not block.startswith("Annexure") else block
            continue
        if cur_id:
            cur.append(re.sub(r"\s{2,}", "  ", line.strip()))
    if cur_id:
        chunks.append((cur_id, " ".join(cur)))
    return chunks


# ---------------------------------------------------------------- rule parsers

def parse_wording(text: str) -> dict:
    flat = re.sub(r"\s+", " ", text)
    w = {"schedule_a": {}, "metal_by_months": [], "deductible": [], "consumables_cap": None}
    m = re.search(r"Version (\d+) · Effective " + DATE_RE, flat)
    if m:
        w["version"] = int(m.group(1))
    m = re.search(r"A1 This wording applies to .*?commence on or after " + DATE_RE + r"(?: and on or before " + DATE_RE + ")?", flat)
    if m:
        w["start_from"] = dt.date(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1)))
        if m.group(4):
            w["start_to"] = dt.date(int(m.group(6)), MONTHS[m.group(5).lower()], int(m.group(4)))
    m = re.search(r"F1 The insured must intimate .*? within (\d+) (hours|days)", flat)
    if m:
        w["intimation"] = (int(m.group(1)), m.group(2))
    m = re.search(r"C4A Under the Consumables add-on, LaneSure pays .*?up to " + MONEY_RE + " per claim", flat)
    w["consumables_cap"] = money(m.group(1)) if m else None
    m = re.search(r"C7 .*?exceeds (\d+)% of the IDV", flat)
    w["total_loss_pct"] = int(m.group(1)) if m else 75
    # Schedule A rows: part group and rate
    sa = re.search(r"Schedule A:(.*?)Schedule B:", text, re.S)
    if sa:
        for line in sa.group(1).splitlines():
            line = line.strip()
            r = re.match(r"(.+?)\s{2,}(\d+%|Nil)$", line)
            if not r:
                continue
            label, rate = r.group(1).lower(), 0 if r.group(2) == "Nil" else int(r.group(2).rstrip("%"))
            if "exceed" in label or "month" in label or "year" in label:
                w["metal_by_months"].append((age_bound_months(label), rate))
            else:
                for mat in material_groups(label):
                    w["schedule_a"][mat] = rate
    sb = re.search(r"Schedule B:(.*?)(Schedule C:|$)", text, re.S)
    if sb:
        for line in sb.group(1).splitlines():
            r = re.match(r"\s*(Up to and including|Above) ([\d,]+) cc\s+" + MONEY_RE, line)
            if r:
                w["deductible"].append((r.group(1).startswith("Up"), money(r.group(2)), money(r.group(3))))
    return w


def age_bound_months(label: str) -> float:
    """'Exceeding 1 year, not exceeding 2 years' -> 24. 'Exceeding 10 years' -> infinity."""
    m = re.search(r"not exceeding (\d+) (month|months|year|years)", label)
    if not m:
        m2 = re.search(r"(\d+) to (\d+) (month|months|year|years)", label)
        if m2:
            n, unit = int(m2.group(2)), m2.group(3)
            return n * (12 if unit.startswith("year") else 1)
        return float("inf")
    n, unit = int(m.group(1)), m.group(2)
    return n * (12 if unit.startswith("year") else 1)


def material_groups(label: str) -> list[str]:
    out = []
    for key, mats in (("rubber", ["rubber"]), ("nylon", ["nylon"]), ("plastic", ["plastic"]), ("tyre", ["tyre", "tube"]),
                      ("batter", ["battery"]), ("fibreglass", ["fibreglass"]), ("glass", ["glass"])):
        if key in label and not (key == "glass" and "fibreglass" in label):
            out += mats
    return out


RULEISH_RE = re.compile(r"up to|limit|approv|withdrawn|lapse|with effect|effective|treated as|no longer|"
                        r"increase|reduc|waive|suspend|cease|revis", re.I)


def parse_circular(text: str, name: str) -> dict:
    flat = re.sub(r"\s+", " ", text)
    c = {"file": name, "text": flat}
    m = re.search(r"(?:Circular|Memo) ((?:LS/CL|[A-Z]{2}-\d)/\d{4}/\d+)", flat)
    c["number"] = m.group(1) if m else name
    c["date"] = parse_date(flat.split("Date:", 1)[1]) if "Date:" in flat else None
    m = re.search(r"Subject: (.*?)(?= 1\. )", flat)
    c["subject"] = m.group(1).strip() if m else ""
    m = re.search(r"To: (.*?) Subject:", flat)
    c["to"] = m.group(1).strip() if m else ""
    c["paragraphs"] = {}
    body = re.split(r" (?:Head of Claims|Regional Claims Head)\b", flat.split("Subject:", 1)[-1])[0]
    for n, t in re.findall(r"(?:^| )(\d{1,2})\. ([A-Z].*?)(?= \d{1,2}\. [A-Z]|$)", body):
        if int(n) == len(c["paragraphs"]) + 1:  # paragraphs run 1, 2, 3...; "paragraph 1." inside a sentence is not a new one
            c["paragraphs"][int(n)] = t.strip()
    c["region"] = (re.search(r"Region ([A-Z][a-z]+-\d)", flat) or [None, None])[1]
    c["cities"] = cities_in(flat)
    c["flood"] = bool(re.search(r"flood|rainfall|waterlogging", c["subject"] + " " + c["paragraphs"].get(1, ""), re.I))
    effects = []
    for n, p in c["paragraphs"].items():
        m = re.search(r"intimated within (\d+) days of the loss is treated as intimated on time", p)
        if m:
            period = re.search(r"between " + DATE_RE + " and " + DATE_RE, c["paragraphs"].get(1, ""))
            effects.append({"kind": "relief_intimation", "days": int(m.group(1)), "para": n,
                            "loss_from": parse_date(period.group(0)) if period else None,
                            "loss_to": all_dates(period.group(0))[1] if period else None})
        m = re.search(r"Claims Executive (?:may )?approves? a payable amount up to " + MONEY_RE, p)
        if m:
            scope = c["paragraphs"].get(1, "")
            win = re.search(r"intimated on or after " + DATE_RE + r"(?: and before " + DATE_RE + ")?", scope)
            ds = all_dates(win.group(0)) if win else []
            effects.append({"kind": "approval_limit", "role": "Claims Executive", "limit": money(m.group(1)), "para": n,
                            "intimated_from": ds[0] if ds else None, "intimated_before": ds[1] if len(ds) > 1 else None})
        m = re.search(r"assessed on photographs when the (?:garage )?estimate is up to " + MONEY_RE, p)
        if m:
            eff = re.search(r"(?:With effect from|From) " + DATE_RE, p)
            effects.append({"kind": "photo_limit", "limit": money(m.group(1)), "para": n,
                            "claim_class": "collision" if "collision" in p else "any",
                            "from": parse_date(eff.group(0)) if eff else c["date"]})
        m = re.search(r"assessed payable amount is up to " + MONEY_RE + r"[^.]*?settled on photographs", p)
        if m:  # judged on the payable amount, not the garage estimate, and scoped by paragraph 1 (cities, loss window)
            period = re.search(r"between " + DATE_RE + " and " + DATE_RE, c["paragraphs"].get(1, ""))
            effects.append({"kind": "photo_settle_payable", "limit": money(m.group(1)), "para": n,
                            "loss_from": all_dates(period.group(0))[0] if period else None,
                            "loss_to": all_dates(period.group(0))[1] if period else None})
        m = re.search(r"(?:Circular )?(LS/CL/\d{4}/\d+)[^.]*? is withdrawn with effect from " + DATE_RE, p)
        if m:
            effects.append({"kind": "withdraws", "target": m.group(1), "from": parse_date(p[m.start(2) - 3:]), "para": n})
        m = re.search(r"lapses on " + DATE_RE, p)
        if m:
            effects.append({"kind": "lapses", "on": parse_date(m.group(0)), "para": n})
    c["effects"] = effects
    # Coverage: a paragraph that reads like a rule change (money or a date, plus rule wording) but produced no
    # structured effect is indexed for retrieval only. KB.coverage_report() lists these so they are never silent.
    c["coverage"] = []
    for n, p in c["paragraphs"].items():
        if n == 1:  # scope paragraph: read by the effect parsers above
            continue
        ruleish = bool(RULEISH_RE.search(p)) and bool(re.search(MONEY_RE + "|" + DATE_RE, p))
        c["coverage"].append({"para": n, "parsed": any(e["para"] == n for e in effects), "ruleish": ruleish})
    return c


KNOWN_CITIES = ["Mumbai", "Delhi", "Bengaluru", "Chennai", "Kolkata", "Hyderabad", "Pune", "Kolhapur", "Satara", "Sangli",
                "Nashik", "Goa", "Mysuru", "Coimbatore", "Gurugram", "Noida", "Ghaziabad", "Thane"]


def cities_in(text: str) -> list[str]:
    return [c for c in KNOWN_CITIES if re.search(r"\b" + c + r"\b", text)]


def parse_table_by_columns(lines: list[str], header_words: list[str]) -> list[dict]:
    """Reads a pdftotext -layout table: column starts come from the header line, and wrapped
    continuation lines are joined into the row above."""
    hdr_i = next(i for i, l in enumerate(lines) if all(w in l for w in header_words))
    hdr = lines[hdr_i]
    starts = [hdr.index(w) for w in header_words]
    rows = []
    for line in lines[hdr_i + 1:]:
        if not line.strip():
            continue
        cells = []
        for j, s in enumerate(starts):
            e = starts[j + 1] if j + 1 < len(starts) else None
            cells.append(line[max(0, s - 2):e - 2 if e else None].strip() if len(line) > s - 2 else "")
        if cells[0] and not cells[0].isdigit() and rows and not re.match(r"^E-", cells[0]):
            break
        if re.match(r"^E-", cells[0]) or not rows:
            rows.append(cells)
        else:
            rows[-1] = [(a + ("" if (a.endswith("-") or not b) else " ") + b).strip() for a, b in zip(rows[-1], cells)]
    return [dict(zip(header_words, r)) for r in rows]


def parse_manual(text: str) -> dict:
    flat = re.sub(r"\s+", " ", text)
    man = {}
    m = re.search(r"1\.14 Metro City: .*?cities, [^:]*: (.*?)\. A city not named", flat)
    man["metro_cities"] = [c.strip() for c in re.split(r",| and ", m.group(1)) if c.strip()] if m else []
    for reg in re.findall(r"Region ([A-Z][a-z]+-\d): The claims region made up of ([^.]*)\.", flat):
        man.setdefault("regions", {})[reg[0]] = [c.strip() for c in re.split(r",| and ", reg[1]) if c.strip()]
    m = re.search(r"7\.3 LaneSure reimburses towing up to " + MONEY_RE + r" per claim when the loss happens within a Metro City, and up to " + MONEY_RE, flat)
    man["towing"] = {"metro": money(m.group(1)), "non_metro": money(m.group(2))} if m else {}
    m = re.search(r"1\.16 Night-time loss: .*?between (\d{1,2}) ?(AM|PM) and (\d{1,2}) ?(AM|PM)", flat)
    if m:
        to24 = lambda h, ap: (int(h) % 12) + (12 if ap == "PM" else 0)
        man["night"] = (to24(m.group(1), m.group(2)), to24(m.group(3), m.group(4)))
    m = re.search(r"4\.6 Where the odometer reading exceeds ([\d,]+) km", flat)
    man["high_use_km"] = money(m.group(1)) if m else None
    # Annexure E: city -> labour tier (a different thing from Metro City, definition 1.14)
    i = text.rfind("City tiers for labour rates")
    tiers = {}
    if i >= 0:
        for city, tier in re.findall(r"^\s*([A-Z][A-Za-z ]+?)\s{2,}([123])\s*$", text[i:], re.M):
            tiers.setdefault(city.strip(), int(tier))
    man["city_tiers"] = tiers
    lines = text.splitlines()
    try:
        i = [i for i, l in enumerate(lines) if "Register of endorsements" in l and "Annexure C" in l][-1]  # the annexure, not the contents line
        rows = parse_table_by_columns(lines[i:i + 40], ["No.", "Amends", "Change", "Effective", "Status"])
        ends = []
        for r in rows:
            r["No."] = re.sub(r"\s+", "", r["No."])
            r["effective"] = parse_date(r["Effective"])
            st = r["Status"].lower()
            r["state"] = "withdrawn" if "withdrawn" in st else "proposed" if ("proposed" in st or "not approved" in st) else "approved" if "approved" in st else st
            ends.append(r)
        man["endorsements"] = ends
    except StopIteration:
        man["endorsements"] = []
    return man


def parse_sop(text: str) -> dict:
    flat = re.sub(r"\s+", " ", text)
    s = {}
    m = re.search(r"Claims Executive approves a payable amount up to " + MONEY_RE, flat)
    s["exec_limit"] = money(m.group(1)) if m else None
    m = re.search(r"Claims Manager approves up to " + MONEY_RE, flat)
    s["manager_limit"] = money(m.group(1)) if m else None
    m = re.search(r"physical survey when the garage estimate exceeds " + MONEY_RE, flat)
    s["photo_limit"] = money(m.group(1)) if m else None
    m = re.search(r"Update the customer at least every (\d+) hours", flat)
    s["update_hours"] = int(m.group(1)) if m else None
    s["statuses"] = dict(re.findall(r"(intimated|surveyed|assessed|approved|settled|rejected|referred): ([^.]*)\.", flat))
    return s


def sop_sections(text: str) -> list[tuple[str, str]]:
    out, cur, buf = [], None, []
    for line in text.splitlines():
        m = re.match(r"^(\d{1,2})\. (.+)$", line.strip())
        if m and len(line) < 60:
            if cur:
                out.append((cur, " ".join(buf)))
            cur, buf = m.group(1), [line.strip()]
        elif cur:
            buf.append(line.strip())
    if cur:
        out.append((cur, " ".join(buf)))
    return out


def parse_bulletin_events(path: str, text: str, unparsed: list | None = None) -> list[dict]:
    name = os.path.basename(path)
    unparsed = unparsed if unparsed is not None else []
    events = []
    for line in text.splitlines():
        line = line.strip("- ").strip()
        m = re.search(r"Correction.*?garage (G-\d+).*?(?:returned to|back in|joined) the cashless network from " + DATE_RE + r", not " + DATE_RE, line)
        if m:
            ds = all_dates(line)
            events.append({"garage": m.group(1), "kind": "correction", "date": ds[0], "replaces": ds[1], "file": name, "line": line})
            continue
        m = re.search(r"From " + DATE_RE + r", garage (G-\d+) (.*?) (is suspended|is back in|has joined|has returned|returned)", line)
        if m:
            kind = "suspended" if "suspended" in m.group(6) else "cashless"
            events.append({"garage": m.group(4), "name": m.group(5), "kind": kind, "date": parse_date(line), "file": name, "line": line})
            continue
        if re.search(r"\bG-\d+\b", line):  # names a garage but matched neither pattern: indexed, not applied
            unparsed.append({"file": name, "line": line})
    return events


def parse_labour_card(path: str) -> dict:
    import openpyxl
    wb_f = openpyxl.load_workbook(path, data_only=False)
    wb_v = openpyxl.load_workbook(path, data_only=True)
    sheets = {ws.title: ws.sheet_state for ws in wb_f.worksheets}
    mult = {}
    for ws in wb_f.worksheets:
        if "multiplier" in ws.title.lower():
            for row in ws.iter_rows(min_row=1, values_only=False):
                if isinstance(row[1].value, (int, float)):
                    mult[(ws.title, row[1].coordinate)] = (str(row[0].value), float(row[1].value))
    rates = {}
    live = next((ws for ws in wb_f.worksheets if ws.sheet_state == "visible" and "rate" in ws.title.lower()), wb_f.worksheets[0])
    vals = wb_v[live.title]
    hdr = [c.value for c in live[1]]
    for r_f, r_v in zip(live.iter_rows(min_row=2), vals.iter_rows(min_row=2)):
        op, base = r_f[0].value, r_f[2].value if len(r_f) > 2 else None
        if not isinstance(base, (int, float)):
            continue
        tiers = {}
        for j in range(3, len(hdr)):
            tier = re.search(r"Tier (\d)", str(hdr[j]))
            if not tier:
                continue
            v = r_v[j].value
            if not isinstance(v, (int, float)):  # formula saved without its value: recompute it
                fm = re.match(r"=ROUND\(C\d+\*'?([^'!]+)'?!\$?B\$?(\d+),\s*0\)", str(r_f[j].value or ""))
                if fm:
                    _, m_val = mult.get((fm.group(1), f"B{fm.group(2)}"), (None, None))
                    v = round(base * m_val) if m_val is not None else None
            tiers[int(tier.group(1))] = v
        rates[str(op)] = {"unit": r_f[1].value, "base": base, "tiers": tiers}
    multipliers = {lbl: v for (_, _), (lbl, v) in mult.items()}
    return {"sheet": live.title, "sheets": sheets, "rates": rates, "multipliers": multipliers}


def parse_garage_register(path: str) -> dict:
    import openpyxl
    ws = openpyxl.load_workbook(path, data_only=True).worksheets[0]
    reg, as_of = {}, None
    for row in ws.iter_rows(values_only=True):
        if row and isinstance(row[0], str) and "as of" in row[0]:
            as_of = parse_date(row[0])
        if row and isinstance(row[0], str) and re.match(r"G-\d+", row[0]):
            reg[row[0]] = {"name": row[1], "city": row[2], "cashless": str(row[3]).strip().lower() == "yes", "since": row[4]}
    return {"as_of": as_of, "garages": reg}


def xlsx_sheet_chunks(path: str) -> list[tuple[str, str, str]]:
    import openpyxl
    out = []
    wb = openpyxl.load_workbook(path, data_only=True)
    for ws in wb.worksheets:
        rows = [" | ".join("" if v is None else str(v) for v in r) for r in ws.iter_rows(values_only=True) if any(v is not None for v in r)]
        status = "superseded" if ws.sheet_state == "veryHidden" or "superseded" in ws.title.lower() else "in_force"
        for i in range(0, len(rows), 40):
            out.append((f"sheet {ws.title}", "\n".join(rows[i:i + 40]), status))
    return out


# ---------------------------------------------------------------- the knowledge base

class KB:
    def __init__(self, data_dir: str):
        self.data_dir = data_dir
        self.docs_dir = os.path.join(data_dir, "documents")
        self.chunks: list[dict] = []
        self.wordings: dict[int, dict] = {}
        self.wording_files: dict[int, str] = {}
        self.addon = {"file": None}
        self.circulars: list[dict] = []
        self.manual: dict = {}
        self.manual_file = None
        self.sop: dict = {}
        self.sop_file = None
        self.grievance = {}
        self.garage_register = {"garages": {}, "as_of": None}
        self.garage_events: list[dict] = []
        self.unparsed_bulletin_lines: list[dict] = []
        self.labour = None
        self.labour_file = None
        self.rate_addendum = None
        self.media: dict[str, dict] = {}  # file name -> media cache entry
        self.unreadable: dict[str, str] = {}
        self.protected: dict[str, str] = {}
        self.surveyor_materials: dict[str, str] = {}
        self.load()

    def add(self, file, locator, text, doc_type, status="in_force", **meta):
        if not text or not text.strip():
            return
        self.chunks.append({"file": file, "locator": locator, "text": re.sub(r"\s+", " ", text).strip(),
                            "doc_type": doc_type, "status": status, "authority": AUTHORITY.get(doc_type, 9), **meta})

    def rel(self, path):
        return os.path.relpath(path, self.docs_dir)

    def load(self):
        cache = load_media_cache()
        paths = sorted(glob.glob(os.path.join(self.docs_dir, "**", "*"), recursive=True))
        for path in paths:
            if os.path.isdir(path):
                continue
            name, rel = os.path.basename(path), self.rel(path)
            low = rel.lower()
            try:
                self.load_one(path, name, rel, low, cache)
            except Exception as e:  # a damaged file must not stop the service
                print(f"ingest: skipped {rel}: {type(e).__name__}: {e}")
                self.unreadable[name] = f"{type(e).__name__}"
        self.garage_events.sort(key=lambda e: (e["date"], e["file"]))

    def load_one(self, path, name, rel, low, cache):
        ext = os.path.splitext(name)[1].lower()
        quarantine = None
        if low.startswith("_archive") or "/_archive/" in low:
            quarantine = "archived"
        elif "draft" in low:
            quarantine = "draft"
        elif "other_insurers" in low:
            quarantine = "other_insurer"
        elif "facilities" in low:
            quarantine = "irrelevant"

        if ext in (".png", ".jpg", ".jpeg", ".wav", ".mp3") or (ext == ".pdf" and self._needs_media(path)):
            h = sha256(path)
            entry = cache.get(h)
            if entry is None and ext in (".wav", ".mp3"):
                text = transcribe_audio(path)
                if text:
                    entry = {"file": name, "kind": "audio", "readable": True, "text": text}
                    local = json.load(open(LOCAL_MEDIA_CACHE)) if os.path.exists(LOCAL_MEDIA_CACHE) else {}
                    local[h] = entry
                    json.dump(local, open(LOCAL_MEDIA_CACHE, "w"), indent=1, ensure_ascii=False)
            if entry is None:
                if ext == ".pdf" and pdf_is_encrypted(path):
                    self.protected[name] = rel
                    self.add(rel, "whole file", f"{name}: password-protected file. Restricted.", "claim_file", "restricted")
                    return
                self.unreadable[name] = "no readable text, and no verified transcript for this exact file"
                self.add(rel, "whole file", f"{name}: could not be read.", "claim_file", "unreadable")
                return
            entry = dict(entry, path=rel)
            self.media[name] = entry
            if not entry.get("readable", True):
                self.unreadable[name] = entry.get("text", "")
                self.add(rel, "whole file", entry.get("text", ""), "claim_file", "unreadable")
                return
            if name.startswith("Circular_"):
                c = parse_circular(entry["text"], rel)
                c["scanned"] = True
                self.circulars.append(c)
                for n, p in c["paragraphs"].items():
                    self.add(rel, f"paragraph {n}", f"{c['number']} ({c['subject']}): {p}", "circular", circular=c["number"])
                return
            if name.startswith("20_Rate_Card_Addendum"):
                self.rate_addendum = dict(entry, file=rel)
                self.add(rel, "Revised Schedule A table", entry["text"], "rate_addendum", effective_policy_start=entry.get("fields", {}).get("effective_policy_start"))
                return
            self.add(rel, "whole file", entry["text"], "claim_file", kind=entry.get("kind"))
            return

        if ext == ".pdf":
            if pdf_is_encrypted(path):
                self.protected[name] = rel
                self.add(rel, "whole file", f"{name}: password-protected. SIU case summaries for Claims Managers only (manual 10.3).", "claim_file", "restricted")
                return
            text = pdf_text(path)
            if not text.strip():
                self.unreadable[name] = "damaged or empty"
                self.add(rel, "whole file", f"{name}: the file is damaged and could not be read.", "claim_file", "unreadable")
                return
            self.load_pdf(path, name, rel, text, quarantine)
        elif ext == ".docx":
            text, changes = docx_text(path)
            title = "\n".join(text.splitlines()[:3]).lower()
            under_review = bool(changes) or "under review" in title or "under_review" in low
            status = quarantine or ("under_review" if under_review else "in_force")
            if not under_review and "sop" in low:
                self.sop = parse_sop(text)
                self.sop_file = rel
                self.sop_text = text
            for sec, body in sop_sections(text):
                self.add(rel, f"section {sec}", body, "sop", status)
            for ch in changes:
                self.add(rel, "tracked change", f"Proposed {ch['type']} (not accepted): {ch['text']}", "sop", "proposed")
        elif ext == ".xlsx":
            if "labour" in low:
                self.labour = parse_labour_card(path)
                self.labour_file = rel
            if "network_garages" in low:
                self.garage_register = parse_garage_register(path)
                self.garage_register_file = rel
            dtype = "labour_card" if "labour" in low else "garage_register" if "garage" in low else "rate_table"
            for loc, body, st in xlsx_sheet_chunks(path):
                self.add(rel, loc, body, dtype, quarantine or st)
        elif ext == ".md":
            text = open(path, encoding="utf-8-sig", errors="replace").read()
            if "bulletin" in low:
                # quarantined bulletins (drafts, archive) report no gaps: they are never applied as rules anyway
                self.garage_events += parse_bulletin_events(path, text, None if quarantine else self.unparsed_bulletin_lines)
                d = re.search(r"(\d{4}-\d{2}-\d{2})", name)
                for line in text.splitlines():
                    if line.strip().startswith("- "):
                        self.add(rel, f"bulletin of {d.group(1) if d else name}", line.strip("- "), "bulletin", quarantine or "in_force")
            elif "faq" in low:
                for qa in re.split(r"\n(?=\*\*)", text):
                    if qa.strip().startswith("**"):
                        self.add(rel, "question: " + qa.split("**")[1][:60], qa, "faq", quarantine or "summary")
            elif "transcript" in low:
                for part in re.split(r"\n(?=## )", text):
                    if part.startswith("## "):
                        self.add(rel, part.splitlines()[0].strip("# "), part, "transcript", quarantine or "in_force")
            else:
                self.add(rel, "whole file", text, "other", quarantine or "in_force")
        elif ext == ".csv":
            rows = read_csv_any(path)
            if "it_service_desk" in low:
                # IT tickets: not a source of claims rules, and they hold credentials. Index the subject only.
                for r in rows:
                    self.add(rel, f"ticket {list(r.values())[0]}", str(r.get("summary", "")), "other", "irrelevant")
            else:
                for i, r in enumerate(rows):
                    self.add(rel, f"row {i + 2}", " | ".join(f"{k}: {v}" for k, v in r.items()), "email", quarantine or "in_force",
                             claim=r.get("claim_no"))

    def _needs_media(self, path) -> bool:
        """A PDF is read from the media cache when it is a scan (no text layer, or an untrusted OCR layer) or an image table."""
        name = os.path.basename(path).lower()
        if "_scan" in name or "fax" in name or "rate_card_addendum" in name:
            return True
        if pdf_is_encrypted(path):
            return False
        return len(pdf_text(path).strip()) < 20 and os.path.getsize(path) > 0

    def load_pdf(self, path, name, rel, text, quarantine):
        low = rel.lower()
        if "policy_wording_private_car" in low and not quarantine:
            w = parse_wording(text)
            v = w.get("version")
            self.wordings[v] = w
            self.wording_files[v] = rel
            for cid, body in split_clauses(text):
                self.add(rel, f"clause {cid}" if not cid.startswith(("Schedule", "Annexure")) else cid, body, "wording", version=v)
            return
        if "addon_covers" in low:
            self.addon = {"file": rel, "text": re.sub(r"\s+", " ", text)}
            for cid, body in split_clauses(text):
                self.add(rel, f"clause {cid}", body, "addon_wording")
            return
        if "motor_claims_manual" in low:
            self.manual = parse_manual(text)
            self.manual_file = rel
            for cid, body in split_clauses(text, SECTION_START, r"^\s*(Annexure [A-Z])"):
                loc = f"section {cid}" if re.match(r"\d", cid) else cid
                if loc == "section 7.3":
                    note = re.search(r"†\s*\n\s*(The limit for losses outside.*?Annexure C\.)", text, re.S)
                    if note:
                        body += " Footnote: " + re.sub(r"\s+", " ", note.group(1))
                self.add(rel, loc, body, "manual")
            for e in self.manual.get("endorsements", []):
                self.add(rel, f"Annexure C endorsement {e['No.']}", f"Endorsement {e['No.']} amends {e['Amends']}: {e['Change']} Effective {e['Effective']}. Status: {e['Status']}.",
                         "manual", "in_force" if e["state"] == "approved" else e["state"])
            # parts reference (Annexure E): part -> material group
            for part, mat in re.findall(r"^\s*([A-Z][A-Za-z ,\-]+?)\s{2,}(Plastic|Metal|Fibreglass|Glass|Tyre|Battery|Rubber|Consumable)\s*$", text, re.M):
                self.surveyor_materials[part.strip().lower()] = mat.lower()
            return
        if "circular" in low or "memo" in low:
            c = parse_circular(text, rel)
            c["regional"] = "memo" in low
            self.circulars.append(c)
            for n, p in c["paragraphs"].items():
                self.add(rel, f"paragraph {n}", f"{c['number']} ({c['subject']}): {p}", "regional_memo" if c["regional"] else "circular",
                         circular=c["number"], region=c["region"])
            return
        if "grievance" in low:
            flat = re.sub(r"\s+", " ", text)
            m = re.search(r"resolves it within (\d+) days", flat)
            self.grievance = {"file": rel, "resolve_days": int(m.group(1)) if m else None}
            for cid, body in split_clauses(text):
                self.add(rel, f"clause {cid}", body, "grievance_policy")
            return
        if "surveyor_guidelines" in low:
            for cid, body in split_clauses(text):
                self.add(rel, f"clause {cid}", body, "guideline")
            return
        dtype = "brochure" if "brochure" in low else "other"
        status = quarantine or ("summary" if dtype == "brochure" else "in_force")
        if "policy_wording" in low or "brochure" in low:  # other insurers' and draft wordings: index, never as a rule
            for cid, body in split_clauses(text):
                self.add(rel, f"clause {cid}", body, "wording" if "wording" in low else dtype, status)
            if not split_clauses(text):
                self.add(rel, "whole file", text, dtype, status)
        else:
            self.add(rel, "whole file", text, dtype, status)

    def health_check(self) -> list[str]:
        """What a correct parse must contain. A non-empty result means a rule table failed to parse, and amounts
        would be wrong; it is logged loudly at startup and shown on /health."""
        problems = []
        if not self.wordings:
            problems.append("no policy wordings parsed")
        for v, w in sorted(self.wordings.items()):
            if not w.get("schedule_a") or "tyre" not in w["schedule_a"] or "plastic" not in w["schedule_a"]:
                problems.append(f"wording v{v}: Schedule A rates not parsed")
            if len(w.get("metal_by_months", [])) < 6:
                problems.append(f"wording v{v}: metal depreciation-by-age bands not parsed")
            if len(w.get("deductible", [])) < 2:
                problems.append(f"wording v{v}: Schedule B deductibles not parsed")
            if not w.get("intimation"):
                problems.append(f"wording v{v}: clause F1 intimation limit not parsed")
        if not self.manual.get("endorsements"):
            problems.append("manual Annexure C endorsements not parsed")
        if not self.manual.get("towing") or not self.manual.get("metro_cities"):
            problems.append("manual towing limits or Metro City list not parsed")
        if not self.sop.get("exec_limit"):
            problems.append("SOP approval limits not parsed")
        if not self.labour or not self.labour.get("rates"):
            problems.append("labour rate card not parsed")
        if not self.garage_register.get("garages"):
            problems.append("network garage register not parsed")
        return problems

    def coverage_report(self) -> list[dict]:
        """Rule-like text that was indexed for retrieval but produced no structured effect. These are the
        silent misses of Decision 2: a changed data room with new wording could change a rule we do not apply."""
        gaps = []
        for c in self.circulars:
            if c.get("date") is None and not c["paragraphs"]:
                continue
            for cv in c.get("coverage", []):
                if cv["ruleish"] and not cv["parsed"]:
                    gaps.append({"file": c["file"], "circular": c["number"], "para": cv["para"],
                                 "text": c["paragraphs"][cv["para"]][:160]})
        for u in self.unparsed_bulletin_lines:
            gaps.append({"file": u["file"], "circular": None, "para": None, "text": u["line"][:160]})
        return gaps

    # ------------------------------------------------ lookups used by the rules engine

    def wording_for_start(self, start: dt.date) -> int:
        """Clause A2: the policy start date picks the wording."""
        best = None
        for v, w in sorted(self.wordings.items()):
            if w.get("start_from") and start >= w["start_from"] and (not w.get("start_to") or start <= w["start_to"]):
                best = v
        return best or max(self.wordings)

    def chunk(self, file_part: str, locator: str) -> dict | None:
        return next((c for c in self.chunks if file_part in c["file"] and c["locator"] == locator), None)

    def circular_in_force(self, c: dict, on: dt.date) -> bool:
        if c.get("date") and c["date"] > on:
            return False
        for e in c["effects"]:
            if e["kind"] == "lapses" and e["on"] and on > e["on"]:
                return False
        for other in self.circulars:
            for e in other["effects"]:
                if e["kind"] == "withdraws" and e["target"] == c["number"] and e["from"] and on >= e["from"]:
                    return False
        return True

    def region_of(self, city: str) -> str | None:
        for reg, cities in self.manual.get("regions", {}).items():
            if city in cities:
                return reg
        return None
