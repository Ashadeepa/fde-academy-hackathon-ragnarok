from pathlib import Path

import pytest

from ingest import text
from ingest.text import load_text


@pytest.fixture(autouse=True)
def report_in_tmp(tmp_path, monkeypatch):
    """Keep test runs out of the committed app/cache/ingest_report.json."""
    monkeypatch.setattr(text, "REPORT_PATH", tmp_path / "ingest_report.json")


def test_markdown_splits_on_paragraphs(tmp_path):
    p = tmp_path / "a.md"; p.write_text("one\n\ntwo\n\nthree")
    assert [c.text for c in load_text(p)] == ["one", "two", "three"]


def test_damaged_pdf_returns_empty_and_does_not_raise(tmp_path):
    p = tmp_path / "bad.pdf"; p.write_bytes(b"%PDF-1.4\n%broken")
    assert load_text(p) == []


def test_password_in_document_text_is_withheld(tmp_path):
    p = tmp_path / "it.csv"; p.write_text('id;resolution\n"T-1";"Password issued to managers: “Opal-77”. Do not forward."\n')
    [chunk] = load_text(p)
    assert "Opal-77" not in chunk.text and "[password withheld]" in chunk.text


def test_archive_is_tagged():
    chunks = load_text(Path("data/documents/_archive/08_Customer_FAQ_2025.md"))
    assert chunks and all(c.meta["status"] == "archived" for c in chunks)  # M2: the status taxonomy says archived


def test_withdrawal_circular_sets_the_end_date_of_the_withdrawn_circular():
    from ingest import Chunk
    from ingest.text import apply_withdrawals

    withdrawn = Chunk("Circular_LS-CL-2026-33_scanned.pdf", "page 1", "Photo limit", {"effective_to": None})
    other = Chunk("Circular_LS-CL-2026-41_scanned.pdf", "page 1", "Flood relief", {"effective_to": None})
    notice = Chunk("Circular_LS-CL-2026-36.pdf", "page 1",
                   "1. Circular LS/CL/2026/33 on photo assessment is withdrawn with effect from 20 October 2026.",
                   {"doc_type": "circular", "effective_to": None})
    apply_withdrawals([withdrawn, other, notice])
    assert withdrawn.meta["effective_to"] == "2026-10-20"
    assert other.meta["effective_to"] is None and notice.meta["effective_to"] is None
