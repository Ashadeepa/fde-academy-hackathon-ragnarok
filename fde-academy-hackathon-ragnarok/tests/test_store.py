import sqlite3

import pytest


def test_store_is_read_only(store):
    with pytest.raises(sqlite3.OperationalError):
        store.conn.execute("update claims set status='x'")


def test_customer_by_name_phone_finds_karan_bose(store):
    assert store.customer_by_name_phone("Karan Bose", "02406 91381") == "CU-10006"


def test_future_survey_is_flagged(store):
    row = {"survey_date": "2026-12-19"}
    assert store.survey_is_future(row) is True
