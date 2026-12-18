"""Merge M2: clause-level chunks, the status taxonomy, one wording version per policy, the spreadsheet loader
and the phone masking fix. No test reaches a model."""
import re

import openpyxl
import pytest

import access
from conftest import KIT, load_all_text_chunks
from ingest import Chunk, text
from ingest.text import load_text
from search import build_index, in_force, rule_source, search, wording_version_for, wording_versions

DOCS = KIT / "data" / "documents"
V4 = DOCS / "01_Policy_Wording_Private_Car_v4.pdf"
MANUAL = DOCS / "16_Motor_Claims_Manual_2026.pdf"
SOP_UNDER_REVIEW = DOCS / "25_Claims_Desk_SOP_v2.4_under_review.docx"
LABOUR = DOCS / "26_Labour_Rate_Card_2026.xlsx"
RATES = DOCS / "06_Rate_Tables.xlsx"
GARAGES = DOCS / "07_Network_Garages_as_of_2026-11-01.xlsx"


@pytest.fixture(autouse=True)
def report_in_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(text, "REPORT_PATH", tmp_path / "ingest_report.json")


@pytest.fixture(scope="module")
def cache():
    return load_all_text_chunks()


def _one(chunks, locator_part):
    found = [c for c in chunks if locator_part in c.locator]
    assert len(found) == 1, (locator_part, [c.locator for c in chunks])
    return found[0]


# ---------------------------------------------------------------- clause split

def test_a_v4_clause_is_its_own_chunk_with_its_heading_and_page():
    chunks = load_text(V4)
    f1 = _one(chunks, "clause F1")
    assert f1.locator == "page 2, clause F1"
    assert f1.meta["page"] == 2 and f1.meta["clause"] == "F1"
    assert "Part F. Claims procedure" in f1.text
    assert "F1 The insured must intimate an own-damage claim to LaneSure within 48 hours" in f1.text
    assert "F2 " not in f1.text and "F1 The insured" in f1.text.splitlines()[-1]
    c4a = _one(chunks, "clause C4A")
    assert "C4A Under the Consumables add-on" in c4a.text and "C5 " not in c4a.text
    assert "Fictional document" not in " ".join(c.text for c in chunks)


def test_a_clause_that_wraps_over_lines_is_joined_and_the_schedules_are_their_own_chunks():
    chunks = load_text(V4)
    a2 = _one(chunks, "clause A2")
    assert "including for losses that occur after 1 October 2026" in " ".join(a2.text.split())
    sched_a = _one(chunks, "Schedule A")
    assert sched_a.locator == "page 3, Schedule A"
    assert "Rubber, nylon and plastic parts 40%" in sched_a.text and "Schedule B" not in sched_a.text
    assert "1,500 cc ₹1,500" in _one(chunks, "Schedule B").text
    assert "5 or more 50%" in _one(chunks, "Schedule C").text  # Schedule C runs on to page 4


def test_manual_sections_keep_their_heading_and_the_7_3_footnote():
    chunks = load_text(MANUAL)
    s73 = _one(chunks, "section 7.3")
    assert s73.locator == "page 5, section 7.3"
    assert "7. Roadside assistance and towing" in s73.text
    assert "7.3 LaneSure reimburses towing up to ₹3,000" in " ".join(s73.text.split())
    assert "revised by an endorsement" in s73.text
    assert "7.4 " not in s73.text
    s114 = _one(chunks, "section 1.14")
    assert "Metro City" in s114.text and "1.15" not in s114.text


def test_manual_endorsements_are_one_chunk_each_with_their_own_status():
    chunks = load_text(MANUAL)
    e07 = _one(chunks, "endorsement E-07")
    assert e07.locator == "page 12, Annexure C endorsement E-07"
    assert "₹2,500" in e07.text and e07.meta["status"] == "in_force"
    assert e07.meta["effective_from"] == "2026-11-01" and e07.meta["amends"] == "7.3"
    e05 = _one(chunks, "endorsement E-05")
    assert e05.meta["status"] == "superseded" and e05.meta["effective_to"] == "2026-07-20"
    assert _one(chunks, "endorsement E-09").meta["status"] == "proposed"
    assert "Satara 3" in _one(chunks, "Annexure E").text


# ---------------------------------------------------------------- statuses

def test_other_insurer_wording_is_other_insurer():
    chunks = load_text(DOCS / "21_Other_Insurers" / "Sahyadri_Health_ArogyaPlus_Policy_Wording.pdf")
    assert chunks and {c.meta["status"] for c in chunks} == {"other_insurer"}
    assert not any(in_force(c.meta) for c in chunks)


def test_docx_insertion_is_proposed_and_the_text_as_it_stands_is_under_review():
    chunks = load_text(SOP_UNDER_REVIEW)
    proposed = [c for c in chunks if c.meta["status"] == "proposed"]
    assert len(proposed) == 1
    assert "24 hours" in proposed[0].text and "6. Turnaround and updates" in proposed[0].text
    stands = _one([c for c in chunks if c.meta["status"] != "proposed"], "section 6")
    assert stands.meta["status"] == "under_review"
    assert "at least every 48 hours" in stands.text and "24" not in stands.text


def test_in_force_sop_sections_carry_their_heading():
    chunks = load_text(DOCS / "04_Claims_Desk_SOP.docx")
    s5 = _one(chunks, "section 5")
    assert s5.meta["status"] == "in_force"
    assert "5. Approval authority" in s5.text and "₹1,50,000" in s5.text and "₹5,00,000" in s5.text


def test_it_export_rows_are_irrelevant_and_faq_is_summary():
    it_rows = load_text(DOCS / "24_IT_Service_Desk_Export_Dec2026.csv")
    assert it_rows and {c.meta["status"] for c in it_rows} == {"irrelevant"}
    faq = load_text(DOCS / "08_Customer_FAQ.md")
    assert faq and {c.meta["status"] for c in faq} == {"summary"}
    assert {c.meta["status"] for c in load_text(DOCS / "30_Facilities_Notice_Dec2026.pdf")} == {"irrelevant"}
    assert {c.meta["status"] for c in load_text(DOCS / "_archive" / "08_Customer_FAQ_2025.md")} == {"archived"}
    assert {c.meta["status"] for c in load_text(DOCS / "_archive" / "Policy_Wording_Private_Car_v6_DRAFT.pdf")} == {"draft"}


def test_the_siu_file_is_one_restricted_chunk_with_no_content():
    [siu] = load_text(DOCS / "23_SIU_Case_Summaries_Nov2026.pdf")
    assert siu.meta["status"] == "restricted" and siu.locator == "whole file"
    assert "password" in siu.text.lower()


def test_in_force_search_keeps_only_in_force_and_rule_search_drops_records():
    chunks = [Chunk("w.pdf", "page 1, clause F1", "towing rule", {"status": "in_force", "doc_type": "wording"}),
              Chunk("faq.md", "para 1", "towing rule", {"status": "summary", "doc_type": "FAQ"}),
              Chunk("sop.docx", "section 6", "towing rule", {"status": "under_review", "doc_type": "SOP"}),
              Chunk("e.csv", "row 1", "towing rule bulletin", {"status": "in_force", "doc_type": "email"}),
              Chunk("t.md", "para 1", "towing rule bulletin", {"status": "in_force", "doc_type": "transcript"}),
              ] + [Chunk(f"x{i}.txt", "para 1", "unrelated words only", {"status": "in_force", "doc_type": "other"})
                   for i in range(8)]  # so the query terms are in under half the chunks and keep a positive weight
    idx = build_index(chunks)
    assert {c.source for c in search(idx, "towing rule", k=10)} == {"w.pdf", "e.csv", "t.md"}
    # the word "bulletin" in the question changes nothing: records are never rule sources
    assert {c.source for c in search(idx, "towing rule bulletin", rule_source, k=10)} == {"w.pdf"}


def test_committed_cache_uses_only_the_status_taxonomy(cache):
    allowed = {"in_force", "summary", "archived", "draft", "other_insurer", "irrelevant", "proposed",
               "under_review", "unreadable", "restricted", "superseded"}
    statuses = {c.meta["status"] for c in cache}
    assert statuses <= allowed
    assert {"in_force", "summary", "archived", "draft", "other_insurer", "irrelevant", "proposed",
            "under_review", "unreadable", "restricted", "superseded"} == statuses


def test_records_are_flagged_by_doc_type_in_the_cache(cache):
    by_source = {c.source: c.meta["doc_type"] for c in cache}
    for source in ("12_Approval_Emails.csv", "13_Helpline_Call_Transcripts.md", "helpline_recording_0412.wav",
                   "24_IT_Service_Desk_Export_Dec2026.csv", "Authorisation_CL-26-0002846_scan.pdf",
                   "chat_screenshot_CL-26-0001886.png", "SV-26-0002811_field_note.jpg"):
        assert not rule_source({"status": "in_force", "doc_type": by_source[source]}), source
    assert rule_source({"status": "in_force", "doc_type": by_source["01_Policy_Wording_Private_Car_v4.pdf"]})


# ---------------------------------------------------------------- wording version

def test_wording_chunks_carry_their_version(cache):
    versions = {c.source: c.meta.get("wording_version") for c in cache if c.meta.get("doc_type") == "wording"}
    assert versions["02_Policy_Wording_Private_Car_v3.pdf"] == "v3"
    assert versions["01_Policy_Wording_Private_Car_v4.pdf"] == "v4"
    assert versions["15_Policy_Wording_Private_Car_v5.pdf"] == "v5"


@pytest.mark.parametrize("start, version", [("2026-09-30", "v3"), ("2026-10-01", "v4"),
                                            ("2026-12-14", "v4"), ("2026-12-15", "v5")])
def test_wording_version_by_start_date_at_the_boundaries(cache, start, version):
    assert wording_version_for(start, wording_versions(cache)) == version


def test_wording_version_by_start_date_matches_the_database(cache, store):
    versions = wording_versions(cache)
    rows = store.conn.execute("select start_date, wording_version from policies").fetchall()
    assert rows and all(wording_version_for(s, versions) == v for s, v in rows)


# ---------------------------------------------------------------- spreadsheets

def test_labour_card_recompute_gives_the_tier_3_painting_rate():
    # The expected value is read from the sheet itself: the base rate in Rates_2026!C2 times the hidden
    # Multipliers!B4 (Tier 3), rounded as the cell formula =ROUND(C2*Multipliers!$B$4,0) says.
    wb = openpyxl.load_workbook(LABOUR)
    assert wb["Rates_2026"]["F2"].value == "=ROUND(C2*Multipliers!$B$4,0)"
    assert wb["Rates_2026"]["A2"].value == "Painting" and wb["Multipliers"].sheet_state == "hidden"
    expected = round(wb["Rates_2026"]["C2"].value * wb["Multipliers"]["B4"].value)
    assert expected == 2040  # scenario E11: painting one panel at a tier 3 garage (G-180, Satara)
    values = text.sheet_values(LABOUR)
    assert values["Rates_2026"]["F2"] == expected
    assert values["Rates_2026"]["D2"] == 3000 and values["Rates_2026"]["E2"] == 2400


def test_labour_card_chunks_hold_recomputed_values_and_every_sheet(tmp_path):
    chunks = load_text(LABOUR)
    sheets = {c.meta["sheet"]: c.meta["status"] for c in chunks}
    assert sheets == {"Rates_2026": "in_force", "Multipliers": "in_force", "Rates_2025_superseded": "superseded"}
    rates = next(c for c in chunks if c.meta["sheet"] == "Rates_2026")
    assert "Painting | per panel | 2400 | 3000 | 2400 | 2040" in rates.text
    assert "Tier 3 | 0.85" in next(c for c in chunks if c.meta["sheet"] == "Multipliers").text
    import json
    report = json.loads((tmp_path / "ingest_report.json").read_text(encoding="utf-8"))
    recomputed = [e for e in report if e["reason"] == "formula recomputed"]
    assert len(recomputed) == 18  # 6 operations x 3 tiers, saved without a cached value
    assert any(e["detail"].startswith("Rates_2026!F2: cached None, recomputed 2040") for e in recomputed)


def test_every_sheet_of_the_rate_tables_and_the_garage_register_is_loaded():
    rate_sheets = {c.meta["sheet"] for c in load_text(RATES)}
    assert rate_sheets == {"Depreciation", "Metal_by_age", "Compulsory_deductible", "NCB", "Approval_limits"}
    garages = load_text(GARAGES)
    assert all(c.meta["status"] == "in_force" and c.meta["doc_type"] == "garage list" for c in garages)
    g180 = [c for c in garages if "G-180 | Galaxy Car Works Satara | Satara | Yes" in c.text]
    assert len(g180) == 1 and "garage_id | garage_name | city | cashless | network_since" in g180[0].text
    assert "as of 1 November 2026" in g180[0].text
    assert sum(c.text.count("\nG-") for c in garages) == 120


# ---------------------------------------------------------------- masking

def test_mask_phone_reduces_a_partly_masked_fragment_to_its_last_four():
    out = access.mask_phone("Mobile +91 ••••• 41692 on the chat")
    assert "41692" not in out and "1692" in out
    assert re.findall(r"\d+", out) == ["1692"]


def test_mask_phone_reduces_a_ten_digit_number_to_its_last_four():
    out = access.mask_phone("Call 9876543210 today")
    assert re.findall(r"\d+", out) == ["3210"] and out.startswith("Call ") and out.endswith(" today")


def test_mask_phone_reduces_a_number_with_spaces_and_plus_91_to_its_last_four():
    out = access.mask_phone("Call +91 98765 43210.")
    assert re.findall(r"\d+", out) == ["3210"] and out.endswith("3210.")


def test_mask_phone_leaves_amounts_dates_and_masked_numbers_alone():
    for kept in ("₹1,50,000", "15 December 2026", "XXXXX X4002", "XXXX XXXX 4426", "CL-26-0001184", "2400 | 3000"):
        assert access.mask_phone(kept) == kept


PHONE_CONTEXT = re.compile(r"(?:\+\d{1,3}[\s-]*|[•*][•*\s]*|X{2,}[X\s]*)(\d[\d\s]*\d)")


def test_no_phone_in_the_committed_cache_shows_more_than_four_digits(cache):
    for c in cache:
        assert c.text == access.mask_all(c.text), (c.source, c.locator)
        for m in PHONE_CONTEXT.finditer(c.text):
            assert len(re.sub(r"\D", "", m.group(1))) <= 4, (c.source, c.locator, m.group(0))
        assert not re.search(r"(?<!\d)\d{10,}(?!\d)", c.text), (c.source, c.locator)


def test_chat_screenshot_mobile_fragment_is_masked_in_the_cache(cache):
    chat = next(c for c in cache if c.source == "chat_screenshot_CL-26-0001886.png")
    assert "41692" not in chat.text and "1692" in chat.text


# ---------------------------------------------------------------- the committed build

def test_committed_cache_is_clause_level_and_loads_every_sheet(cache):
    locators = {(c.source, c.locator) for c in cache}
    assert ("01_Policy_Wording_Private_Car_v4.pdf", "page 2, clause F1") in locators
    assert ("16_Motor_Claims_Manual_2026.pdf", "page 5, section 7.3") in locators
    assert not any(c.source == "01_Policy_Wording_Private_Car_v4.pdf" and re.fullmatch(r"page \d+", c.locator)
                   for c in cache)
    sheets = {(c.source, c.meta.get("sheet")) for c in cache if c.source.endswith(".xlsx")}
    assert ("26_Labour_Rate_Card_2026.xlsx", "Multipliers") in sheets
    assert ("26_Labour_Rate_Card_2026.xlsx", "Rates_2025_superseded") in sheets
    assert ("06_Rate_Tables.xlsx", "Approval_limits") in sheets
    assert ("07_Network_Garages_as_of_2026-11-01.xlsx", "Network") in sheets


def test_committed_chunk_counts_by_status(cache):
    # The counts of the M2 build (tools/build_cache.py); a change to the data room or the splitter changes them.
    from collections import Counter
    assert len(cache) == 709
    assert Counter(c.meta["status"] for c in cache) == {
        "in_force": 631, "other_insurer": 20, "archived": 13, "summary": 11, "under_review": 11, "irrelevant": 8,
        "draft": 8, "superseded": 2, "proposed": 2, "unreadable": 2, "restricted": 1}
    assert Counter(c.meta.get("wording_version") for c in cache if c.meta.get("wording_version")) == {
        "v3": 40, "v4": 40, "v5": 40, "v6": 8}


def test_committed_report_shows_no_model_was_needed():
    import json
    report = json.loads((KIT / "app" / "cache" / "ingest_report.json").read_text(encoding="utf-8"))
    reasons = {e["reason"] for e in report}
    assert not reasons & {"needs key", "failed", "no text loader", "no text layer"}
    assert sum(e["reason"] == "formula recomputed" for e in report) == 18
