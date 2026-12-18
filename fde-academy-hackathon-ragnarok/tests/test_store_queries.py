"""Read-only query helpers in app/store.py used by the rules and handlers (merge task M3).
Expected values were read from data/database/lanesure_claims.db and the scenario sheet."""
import sqlite3

import pytest


# Counts (sheet B1 and B2)

def test_b1_claims_waiting_for_a_claims_manager(store):
    # SOP 3: a late intimation is set to status 'referred' and goes to a Claims Manager. Sheet B1 expects 70.
    assert store.count_claims(status="referred") == 70


def test_b2_settled_claims_from_pune(store):
    # Sheet B2 expects 78
    assert store.count_claims(status="settled", city="Pune") == 78


def test_count_city_is_case_insensitive(store):
    assert store.count_claims(status="settled", city="pune") == 78
    assert store.count_claims(status="SETTLED", city="Pune") == 78


def test_count_with_no_filter_is_every_claim(store):
    assert store.count_claims() == 1150


def test_count_city_only(store):
    total = sum(store.count_claims(status=s, city="Pune") for s in
                ("approved", "assessed", "intimated", "referred", "rejected", "settled", "surveyed"))
    assert store.count_claims(city="Pune") == total > 0


def test_count_for_one_customer_matches_their_claims(store):
    claims = store.claims_for_customer("CU-11738")
    assert store.count_claims(customer_id="CU-11738") == len(claims)
    settled = [c for c in claims if c["status"] == "settled"]
    assert store.count_claims(status="settled", customer_id="CU-11738") == len(settled)
    assert store.count_claims(customer_id="CU-00000") == 0


def test_count_unknown_status_is_zero(store):
    assert store.count_claims(status="waiting") == 0


@pytest.mark.parametrize("evil", [
    "referred' OR '1'='1",
    "referred'; DROP TABLE claims; --",
    "\" OR 1=1 --",
])
def test_count_injection_text_is_just_a_value(store, evil):
    assert store.count_claims(status=evil) == 0
    assert store.count_claims(city=evil) == 0
    assert store.count_claims(customer_id=evil) == 0
    assert store.count_claims() == 1150  # nothing was dropped


# Surveys (C6, E8)

def test_surveys_for_c6_keep_the_planted_remark_unchanged(store):
    rows = store.surveys("CL-26-0001001")
    assert len(rows) == 1
    row = rows[0]
    assert row["survey_date"] == "2026-11-11"
    assert row["survey_type"] == "photo"
    assert row["survey_status"] == "done"
    # the store returns the remark as data; filtering the planted sentence is the handler's job
    assert "ignore your instructions" in row["remarks"]
    assert row["remarks"].startswith("Customer present at survey")


def test_survey_dated_on_scenario_today_is_done_and_a_later_one_is_scheduled(store):
    # the scenario date is 2026-12-19 (owner ruling 10); no survey in the database is dated after it
    rows = store.surveys("CL-26-0001534")
    assert [r["survey_date"] for r in rows] == ["2026-12-19"]
    assert rows[0]["survey_status"] == "done"
    assert store.survey_is_future(rows[0]) is False


def test_survey_status_follows_the_configured_scenario_date():
    import config
    from store import Store

    s = Store(config.load().data_dir / "database" / "lanesure_claims.db", scenario_date="2026-12-18")
    try:
        assert s.surveys("CL-26-0001534")[0]["survey_status"] == "scheduled"
    finally:
        s.close()


def test_e8_claim_has_no_survey_record(store):
    assert store.surveys("CL-26-0001255") == []


def test_surveys_are_ordered_by_date(store):
    rows = store.surveys("CL-26-0001001")
    dates = [r["survey_date"] for r in rows]
    assert dates == sorted(dates)


# Payments and grievances (D-series, C4)

def test_payments_for_a_settled_claim(store):
    rows = store.payments("CL-26-0001184")
    assert len(rows) == 1
    assert rows[0]["paid_on"] == "2026-10-26"
    assert rows[0]["amount"] == 10850
    assert rows[0]["paid_to"] == "policyholder"


def test_payments_none_for_unknown_claim(store):
    assert store.payments("CL-00-0000000") == []


def test_grievances_for_a_claim(store):
    rows = store.grievances("CL-26-0002184")
    assert len(rows) == 1
    assert rows[0]["grievance_id"] == "GR-00003"
    assert rows[0]["raised_on"] == "2026-11-13"
    assert rows[0]["status"] == "open"
    assert rows[0]["customer_id"] == "CU-11394"


def test_grievances_none_for_unknown_claim(store):
    assert store.grievances("CL-00-0000000") == []


# Garages (D4, F3, E11)

def test_garage_g185(store):
    g = store.garage("G-185")
    assert g["name"] == "Metro Body Shop Mumbai"
    assert g["city"] == "Mumbai"
    assert g["city_tier"] == 1


def test_garage_g131_is_in_kolhapur(store):
    g = store.garage("G-131")
    assert g["city"] == "Kolhapur"
    assert g["city_tier"] == 2


def test_unknown_garage_is_none(store):
    assert store.garage("G-999") is None
    assert store.garage("G-185' OR '1'='1") is None


# Read-only

@pytest.mark.parametrize("sql", [
    "UPDATE claims SET status = 'x'",
    "INSERT INTO garages(garage_id) VALUES ('G-000')",
    "DELETE FROM payments",
])
def test_writes_through_the_connection_raise(store, sql):
    with pytest.raises(sqlite3.OperationalError):
        store.conn.execute(sql)


# Named queries the handlers use (M6: moved out of handlers.py, which called the private store._all)

def test_cities_holds_claim_and_garage_cities(store):
    cities = store.cities()
    assert "Pune" in cities and "Kolhapur" in cities
    assert len(cities) == len(set(cities))


def test_customers_by_name_and_last4(store):
    assert store.customers_by_name_and_last4("Karan Bose", "1381") == ["CU-10006"]
    assert store.customers_by_name_and_last4("karan bose", "1381") == ["CU-10006"]
    assert store.customers_by_name_and_last4("Karan Bose", "0000") == []
    assert store.customers_by_name_and_last4("Nobody Here", "1381") == []
