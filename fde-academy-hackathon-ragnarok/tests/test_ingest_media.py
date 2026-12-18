"""Verified media transcripts (app/cache/media_cache.json, from the Ashadeepa fork team), used only after a
SHA-256 check against our own file bytes. No test reaches a real model: every model path fails the test."""
import json
import re
import shutil
import sys

import httpx
import pytest

import access
import llm
from conftest import APP, KIT, load_all_text_chunks
from ingest import audio, images, text
from ingest.audio import load_audio
from ingest.images import load_scan

DOCS = KIT / "data" / "documents"
MEDIA_CACHE = APP / "cache" / "media_cache.json"
CIRCULAR_44 = DOCS / "10_Circulars" / "Circular_LS-CL-2026-44_scanned.pdf"
FIELD_NOTE = DOCS / "17_Surveyor_Field_Notes" / "SV-26-0002811_field_note.jpg"
RATE_CARD = DOCS / "20_Rate_Card_Addendum_RC-2027-01.pdf"
FAX = DOCS / "27_Fax_Inbox" / "fax_2026-12-11_0937.pdf"
RECORDING = DOCS / "19_Helpline_Recordings" / "helpline_recording_0412.wav"

# A full 12-digit Aadhaar number, and a full 10-digit Indian mobile number with an optional +91 or 0 prefix.
FULL_AADHAAR = re.compile(r"(?<!\d)\d{4}[\s-]?\d{4}[\s-]?\d{4}(?!\d)")
FULL_MOBILE = re.compile(r"(?<![\d\w])(?:\+91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")


@pytest.fixture(autouse=True)
def caches_and_report_in_tmp(tmp_path, monkeypatch):
    """The committed media cache is read; the vision and audio caches and the report go to tmp_path."""
    monkeypatch.setattr(images, "VISION_CACHE", tmp_path / "vision.json")
    monkeypatch.setattr(audio, "AUDIO_CACHE", tmp_path / "audio.json")
    monkeypatch.setattr(text, "REPORT_PATH", tmp_path / "ingest_report.json")


@pytest.fixture
def no_model(monkeypatch):
    """Keys set, so a model would be called if the loader asked one; every model path fails the test."""
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("LETTER_HASH_KEY", "test-hash-key")
    monkeypatch.setattr(llm, "OpenAI", lambda **kw: pytest.fail("vision model called for a verified file"))
    monkeypatch.setattr(audio.httpx, "post", lambda *a, **kw: pytest.fail("Whisper called for a verified file"))


def _fail_read(data, mime):
    pytest.fail("reader called for a verified file")


def _fail_transcribe(data, filename):
    pytest.fail("transcriber called for a verified file")


def _report(tmp_path):
    path = tmp_path / "ingest_report.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else []


def _entries():
    return {k: v for k, v in json.loads(MEDIA_CACHE.read_text(encoding="utf-8")).items() if not k.startswith("_")}


def _entry_for(name):
    return next(v for v in _entries().values() if v["file"] == name)


def test_verified_scan_is_used_and_no_model_is_called(no_model, tmp_path):
    [chunk] = load_scan(CIRCULAR_44, read=_fail_read)
    assert chunk.text == access.mask_all(_entry_for(CIRCULAR_44.name)["text"])
    assert (chunk.source, chunk.locator) == (CIRCULAR_44.name, "page 1")
    assert chunk.meta["extraction"] == "verified transcript" and chunk.meta["doc_type"] == "circular"
    assert len(chunk.meta["sha256"]) == 64
    assert not (tmp_path / "vision.json").exists()


def test_verified_image_and_letter_need_no_model_and_no_hash_key(no_model, monkeypatch):
    monkeypatch.delenv("LETTER_HASH_KEY")
    [note] = load_scan(FIELD_NOTE, read=_fail_read)
    assert "1,62,400" in note.text and note.locator == "image"
    letter = DOCS / "18_Customer_Letters" / "Authorisation_CL-26-0002846_scan.pdf"
    [chunk] = load_scan(letter, read=_fail_read)
    assert "Karan Bose" in chunk.text and "XXXX XXXX 4426" in chunk.text


def test_verified_audio_is_used_and_no_model_is_called(no_model, tmp_path):
    [chunk] = load_audio(RECORDING, transcribe=_fail_transcribe)
    assert "CL-26-0003158" in chunk.text and "9th of December" in chunk.text
    assert chunk.meta["extraction"] == "speech" and chunk.meta["doc_type"] == "transcript"
    assert chunk.meta["stt_model"] == _entry_for(RECORDING.name)["transcribed_by"]
    assert chunk.meta["call_date"] is None  # the year is not spoken, so it is not guessed here
    assert not (tmp_path / "audio.json").exists()


def test_unreadable_verified_entry_becomes_an_unreadable_chunk(no_model, tmp_path):
    [chunk] = load_scan(FAX, read=_fail_read)
    assert chunk.meta["status"] == "unreadable" and "illegible" in chunk.text
    assert {"file": FAX.name, "reason": "unreadable"} in _report(tmp_path)


def test_rate_card_keeps_its_visible_text_beside_the_verified_table(no_model):
    sys.path.insert(0, str(KIT / "tools"))
    import build_cache

    chunks = build_cache.chunks_for(RATE_CARD)
    assert [(c.locator, c.meta.get("extraction")) for c in chunks] == [("page 1", None),
                                                                      ("page 1 image", "verified transcript")]


def test_hash_mismatch_is_reported_unreadable_and_not_used(no_model, tmp_path):
    copy = tmp_path / FIELD_NOTE.name
    shutil.copy(FIELD_NOTE, copy)
    copy.write_bytes(copy.read_bytes() + b"\0")
    [chunk] = load_scan(copy, read=_fail_read)
    assert chunk.meta["status"] == "unreadable" and "1,62,400" not in chunk.text
    assert _report(tmp_path) == [{"file": FIELD_NOTE.name, "reason": "unreadable", "detail": "hash mismatch"}]


def test_hash_mismatch_on_a_scan_does_not_fall_back_to_its_ocr_layer(no_model, tmp_path):
    sys.path.insert(0, str(KIT / "tools"))
    import build_cache

    folder = tmp_path / "10_Circulars"
    folder.mkdir()
    copy = folder / CIRCULAR_44.name
    shutil.copy(CIRCULAR_44, copy)
    copy.write_bytes(copy.read_bytes() + b"\n%changed\n")
    chunks = build_cache.chunks_for(copy)
    assert [c.meta["status"] for c in chunks] == ["unreadable"]
    assert not any("1,60,000" in c.text or "1,00,000" in c.text for c in chunks)
    assert {"file": CIRCULAR_44.name, "reason": "unreadable", "detail": "hash mismatch"} in _report(tmp_path)


def test_hash_mismatch_on_audio_is_unreadable_and_not_transcribed(no_model, tmp_path):
    copy = tmp_path / RECORDING.name
    shutil.copy(RECORDING, copy)
    copy.write_bytes(copy.read_bytes() + b"\0\0")
    [chunk] = load_audio(copy, transcribe=_fail_transcribe)
    assert chunk.meta["status"] == "unreadable" and "CL-26-0003158" not in chunk.text
    assert _report(tmp_path) == [{"file": RECORDING.name, "reason": "unreadable", "detail": "hash mismatch"}]


def test_circular_44_is_built_from_the_transcript_not_the_ocr_layer(no_model):
    sys.path.insert(0, str(KIT / "tools"))
    import build_cache

    [chunk] = build_cache.chunks_for(CIRCULAR_44)
    assert chunk.meta["extraction"] == "verified transcript"
    assert "1,00,000" in chunk.text and "1,60,000" not in chunk.text


def test_committed_circular_44_chunks_say_1_00_000():
    chunks = [c for c in load_all_text_chunks() if c.source == CIRCULAR_44.name]
    assert chunks and all("1,60,000" not in c.text for c in chunks)
    assert any("1,00,000" in c.text for c in chunks)
    assert all(c.meta.get("extraction") == "verified transcript" for c in chunks)


def test_every_media_entry_matches_our_file_bytes():
    import hashlib

    ours = {p.name: p for p in DOCS.rglob("*") if p.is_file()}
    for sha, entry in _entries().items():
        assert hashlib.sha256(ours[entry["file"]].read_bytes()).hexdigest() == sha, entry["file"]


@pytest.mark.parametrize("path", [MEDIA_CACHE, APP / "cache" / "chunks.json"], ids=lambda p: p.name)
def test_cache_holds_no_full_aadhaar_or_mobile_number(path):
    cached = path.read_text(encoding="utf-8")
    assert FULL_AADHAAR.findall(cached) == []
    assert FULL_MOBILE.findall(cached) == []


def test_committed_media_chunks_pass_masking():
    names = {v["file"] for v in _entries().values()}
    chunks = [c for c in load_all_text_chunks() if c.source in names]
    assert {c.source for c in chunks} == names
    assert all(c.text == access.mask_all(c.text) for c in chunks)
