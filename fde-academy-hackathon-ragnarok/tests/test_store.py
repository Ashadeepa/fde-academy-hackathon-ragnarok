import sqlite3

import pytest


def test_store_is_read_only(store):
    with pytest.raises(sqlite3.OperationalError):
        store.conn.execute("update claims set status='x'")


def test_customer_by_name_phone_finds_karan_bose(store):
    assert store.customer_by_name_phone("Karan Bose", "02406 91381") == "CU-10006"


def test_future_survey_is_flagged(store):
    # the scenario date is 2026-12-19 (owner ruling 10): a survey dated after it has not happened yet
    assert store.survey_is_future({"survey_date": "2026-12-20"}) is True
    assert store.survey_is_future({"survey_date": "2026-12-19"}) is False


def test_missing_survey_date_is_not_future(store):
    assert store.survey_is_future({"survey_date": None}) is False
    assert store.survey_is_future({}) is False


def test_store_can_be_used_from_another_thread_and_closed():
    import threading

    import config
    from store import Store

    s = Store(config.load().data_dir / "database" / "lanesure_claims.db")
    seen = []
    t = threading.Thread(target=lambda: seen.append(s.claim("CL-26-0001184")["status"]))
    t.start()
    t.join()
    assert seen == ["settled"]
    s.close()
    with pytest.raises(sqlite3.ProgrammingError):
        s.claim("CL-26-0001184")


def test_policies_for_customer(store):
    assert "LS-PC-26-012775" in {p["policy_no"] for p in store.policies_for_customer("CU-11738")}
    assert store.policies_for_customer("CU-00000") == []
