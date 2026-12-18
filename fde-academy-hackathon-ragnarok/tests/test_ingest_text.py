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
    assert chunks and all(c.meta["status"] == "archive" for c in chunks)
