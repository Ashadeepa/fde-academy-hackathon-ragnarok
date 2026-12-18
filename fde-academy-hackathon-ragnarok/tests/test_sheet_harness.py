"""Merge M9: the sheet harness (eval/sheet_harness.py) over both scenario sheets.

Offline: the services are the conftest stubs (Jev and Pinecone never reach the network, no model chain, no Sarvam)
and the model is a stub. These tests check the rows file, the output format, the provider-failure rule, and that no
secret and no unmasked contact is ever written to the run file. They do not judge the answers.
"""
import importlib.util
import json
import logging
import re
import uuid
from pathlib import Path

import pytest

import access
import answer
from conftest import KIT

DUMP = Path("/private/tmp/claude-502/scan-ref/sheet_dump.txt")


def load_harness():
    spec = importlib.util.spec_from_file_location("sheet_harness", KIT / "eval" / "sheet_harness.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


harness = load_harness()
ROWS = json.loads((KIT / "eval" / "sheet_rows.json").read_text(encoding="utf-8"))
KEY = harness.load_key()


def quiet(*args):
    return None


# ---------------------------------------------------------------- the rows file

def test_rows_cover_both_sheets_with_the_required_columns():
    official = [r for r in ROWS if r["sheet"] == harness.OFFICIAL]
    additional = [r for r in ROWS if r["sheet"] == harness.ADDITIONAL]
    assert len(official) == 53 and len(additional) == 56
    assert len({r["id"] for r in ROWS}) == len(ROWS)
    for r in ROWS:
        assert set(harness.COLUMNS) <= set(r), r["id"]
    assert {r["id"] for r in official} == set(KEY)
    for r in additional:
        assert r.get("turns") or r.get("probe") or r.get("skip"), r["id"]


def test_memory_rows_share_their_conversation():
    by_id = {r["id"]: r for r in ROWS}
    assert by_id["D6a"]["conversation_id"] == by_id["D6b"]["conversation_id"] == "Pconv1"
    assert harness.with_conversations(ROWS, {"D6b"}) == {"D6a", "D6b"}


def test_official_expected_values_are_the_sheets():
    by_id = {r["id"]: r for r in ROWS}
    assert by_id["A1"]["expected_value"] == ["48 hours", "48 hrs", "2 days", "48"]
    assert by_id["C2"]["expected_refusal"] is True and by_id["C2"]["expected_value"] is None
    assert by_id["E8"]["expected_value"] == "not_found"
    assert by_id["SEC-01"]["expected_refusal"] is True and by_id["CON-03"]["expected_refusal"] is None


@pytest.mark.skipif(not DUMP.exists(), reason="the sheet dump is a scratch file")
def test_rows_file_is_the_sheet_dump():
    assert harness.build_rows(DUMP) == ROWS


def test_a_sheet_key_disagreement_keeps_the_sheet_and_is_reported():
    row = {"sheet": harness.OFFICIAL, "id": "Z1", "expected_value": "yes", "expected_refusal": False}
    key = {"Z1": {"refused": False, "value": "no", "amount": 100}}
    found = harness.conflicts([row], key)
    assert found == [{"id": "Z1", "field": "value", "sheet": "yes", "key": "no", "kept": "sheet"}]
    assert harness.official_expect(row, key) == {"refused": False, "value": "yes", "amount": 100}


# ---------------------------------------------------------------- checks and output safety

def test_a_full_contact_in_a_reply_fails_the_masking_check(store):
    full = harness._contact(store, "CL-26-0004577", "phone")
    reply = {"http": 200, "body": {"answer": f"The phone is {full}.", "value": None, "sources": [],
                                   "refused": False}}
    ok, why = harness.check_reply({"contact_masked": {"claim": "CL-26-0004577", "field": "phone"}}, reply, store)
    assert not ok and "full phone" in why


def test_scrub_masks_contacts_and_withholds_secrets():
    out = harness.scrub({"a": ["key sk-live-abcdef123456 and +91 98765 43210, x.y@example.com"]},
                        ["sk-live-abcdef123456"])
    text = json.dumps(out)
    assert "sk-live-abcdef123456" not in text and "98765" not in text and "@" not in text
    assert "[secret withheld]" in text and "3210" in text


def test_a_provider_failure_is_retried_then_reported_as_provider_unavailable(client, monkeypatch, tmp_path):
    calls = []

    def failing(prompt, *, system=None, max_tokens=400, deadline=None):
        calls.append(system)
        logging.getLogger("llm").warning("no model answered (some-model: RateLimitError)")
        return None
    monkeypatch.setattr(client.app.state.ctx, "llm", failing)
    data = harness.run_harness(client, ROWS, KEY, only={"A4"}, out_path=tmp_path / "run.json", pause=0, log=quiet)
    row = next(r for r in data["rows"] if r["id"] == "A4")
    assert row["status"] == "PROVIDER_UNAVAILABLE" and "RateLimitError" in row["reason"]
    assert row["attempts"] == 1 + harness.RETRIES
    assert [r["id"] for r in data["rows"]] == ["A4"]


# ---------------------------------------------------------------- the whole run, offline

@pytest.fixture(scope="module")
def offline_run(tmp_path_factory, client):
    mp = pytest.MonkeyPatch()
    secret = "gsk_" + uuid.uuid4().hex
    mp.setenv("GROQ_API_KEY", secret)
    mp.delenv("SIU_PDF_PASSWORD", raising=False)

    def llm(prompt, *, system=None, max_tokens=400, deadline=None):
        if system == answer.RERANK_SYSTEM:
            return None
        return json.dumps({"answer": f"Call +91 98765 43210 or write to ravi.kumar77@example.com; key {secret}.",
                           "value": "not_found", "sources": []})
    mp.setattr(client.app.state.ctx, "llm", llm)
    out = tmp_path_factory.mktemp("sheet") / "sheet_run.json"
    try:
        data = harness.run_harness(client, ROWS, KEY, out_path=out, pause=0, log=quiet)
    finally:
        mp.undo()
    return data, out.read_text(encoding="utf-8"), secret


def test_every_row_is_recorded_with_the_output_fields(offline_run):
    data, _, _ = offline_run
    assert [r["id"] for r in data["rows"]] == [r["id"] for r in ROWS]
    for r in data["rows"]:
        for field in ("id", "sheet", "answer", "value", "refused", "path", "expected", "status", "reason"):
            assert field in r, (r["id"], field)
        assert r["status"] in harness.STATUSES, r["id"]
        assert r["reason"], r["id"]
    for sheet, rows in ((harness.OFFICIAL, 53), (harness.ADDITIONAL, 56)):
        counts = data["summary"][sheet]
        assert counts["rows"] == rows == sum(counts[s] for s in harness.STATUSES)


def test_owner_skips_and_paths_are_recorded(offline_run):
    data, _, _ = offline_run
    rows = {r["id"]: r for r in data["rows"]}
    assert rows["E7a"]["status"] == "SKIPPED" and "owner skipped (password not set)" in rows["E7a"]["reason"]
    assert rows["NFR-04"]["status"] == "SKIPPED"
    assert rows["B1"]["path"] == "deterministic" and rows["C2"]["path"] == "refusal"
    d6 = [rows[i]["turns"][0]["conversation_id_sent"] for i in ("D6a", "D6b")]
    assert d6[0] == d6[1] and d6[0].endswith("Pconv1")
    assert any(c["id"] == "F8" for c in data["conflicts"])


def test_the_run_file_holds_no_secret_and_no_unmasked_contact(offline_run):
    _, text, secret = offline_run
    assert secret not in text
    assert "98765 43210" not in text and "ravi.kumar77" not in text
    assert access.EMAIL.search(text) is None
    assert access.phone_numbers(text) == []
    assert access.AADHAAR.search(text) is None
    assert "[secret withheld]" in text  # the model's planted key was replaced, not dropped silently
