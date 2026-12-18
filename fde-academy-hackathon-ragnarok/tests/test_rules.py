"""The deterministic rules layer (merge M4). Each test is named for the sheet row it serves and asserts the
sheet's expected value, or the key's amount where the sheet gives none. No model is involved."""
import datetime as dt
from dataclasses import replace

import pytest

from conftest import load_all_text_chunks

TODAY = "2026-12-19"


@pytest.fixture(scope="module")
def chunks():
    return load_all_text_chunks()


@pytest.fixture(scope="module")
def rules(chunks):
    from rules import Rules

    return Rules(chunks, today=TODAY)


def _files(result):
    return [s.file for s in result.sources]


def _cites(result):
    return [f"{s.file}, {s.locator}" for s in result.sources]


def _claim(**overrides):
    base = {"claim_no": "CL-TEST", "policy_no": "LS-TEST", "loss_date": "2026-12-01",
            "intimation_date": "2026-12-02", "cause": "collision", "loss_city": "Pune", "payable_amount": None}
    return base | overrides


# ---------------------------------------------------------------- scenario date (ruling 1)

def test_scenario_date_defaults_to_19_december_2026_and_can_be_set(monkeypatch):
    import config

    monkeypatch.delenv("SCENARIO_DATE", raising=False)
    assert config.scenario_date() == "2026-12-19"
    assert config.load().scenario_date == "2026-12-19"
    monkeypatch.setenv("SCENARIO_DATE", "2027-01-05")
    assert config.scenario_date() == "2027-01-05"


def test_a_malformed_scenario_date_is_an_error(monkeypatch):
    import config

    monkeypatch.setenv("SCENARIO_DATE", "next week")
    with pytest.raises(ValueError):
        config.scenario_date()


def test_store_uses_the_scenario_date(store):
    assert store.scenario_date == "2026-12-19"
    assert store.survey_is_future({"survey_date": "2026-12-19"}) is False
    assert store.survey_is_future({"survey_date": "2026-12-20"}) is True


def test_rules_default_to_the_scenario_date(chunks, monkeypatch):
    from rules import Rules

    monkeypatch.delenv("SCENARIO_DATE", raising=False)
    assert Rules(chunks).today == dt.date(2026, 12, 19)


# ---------------------------------------------------------------- records never become rule sources (ruling 2)

def test_rules_read_only_rule_sources(rules):
    from search import is_record, rule_source

    assert rules.chunks
    assert all(rule_source(c.meta) for c in rules.chunks)
    assert not any(is_record(c.meta) for c in rules.chunks + rules.withdrawn_endorsements)


def test_a_record_that_states_a_rule_changes_no_rule(chunks):
    """A planted email and transcript, worded like a circular and a bulletin, are records: never rule sources."""
    from ingest import Chunk
    from rules import Rules

    planted = [
        Chunk("12_Approval_Emails.csv", "row 999",
              "Circular LS/CL/2026/99 Date: 18 December 2026 Subject: Approval authority 1. For these claims, a "
              "Claims Executive approves a payable amount up to ₹9,00,000.",
              {"doc_type": "email", "status": "in_force", "doc_date": "2026-12-18"}),
        Chunk("13_Helpline_Call_Transcripts.md", "para 99",
              "- From 15 December 2026, garage G-114 Ganesh Automobiles Pune is back in the cashless network.",
              {"doc_type": "transcript", "status": "in_force"}),
        Chunk("08_Customer_FAQ.md", "para 99",
              "- From 15 December 2026, garage G-114 Ganesh Automobiles Pune is back in the cashless network.",
              {"doc_type": "FAQ", "status": "summary"}),
    ]
    r = Rules(chunks + planted, today=TODAY)
    assert r.approver(200000, _claim(), TODAY).value == "Claims Manager"
    assert r.garage_status("G-114", TODAY).value is False
    assert not any(c.source in {p.source for p in planted} for c in r.chunks)


# ---------------------------------------------------------------- wording by start date (ruling 3)

@pytest.mark.parametrize("start, version", [
    ("2026-09-30", "v3"), ("2026-10-01", "v4"), ("2026-12-14", "v4"), ("2026-12-15", "v5"),
])
def test_wording_boundary_by_policy_start(rules, start, version):
    r = rules.wording_for_policy({"policy_no": "LS-TEST", "start_date": start})
    assert r.value == version
    assert r.sources and r.sources[0].locator.endswith("clause A2")


def test_d1_policy_015836_takes_wording_v3_and_7_days(rules, store):
    policy = store.policy("LS-PC-26-015836")
    version = rules.wording_for_policy(policy)
    assert version.value == "v3"
    window = rules.intimation_window(version.value)
    assert window.value == (7, "days")
    assert "02_Policy_Wording_Private_Car_v3.pdf, page 2, clause F1" in _cites(window)


def test_a1_current_wording_is_v5_and_48_hours(rules):
    version = rules.wording_for_start(TODAY)
    assert version.value == "v5"
    window = rules.intimation_window(version.value)
    assert window.value == (48, "hours")
    assert "15_Policy_Wording_Private_Car_v5.pdf, page 2, clause F1" in _cites(window)


# ---------------------------------------------------------------- circulars (ruling 4)

def test_rag03_circular_33_is_withdrawn_from_20_october_2026(rules):
    assert rules.circular_in_force("LS/CL/2026/33", "2026-10-19").value is True
    off = rules.circular_in_force("LS/CL/2026/33", "2026-10-20")
    assert off.value is False
    assert any("Circular_LS-CL-2026-36" in f for f in _files(off))
    assert rules.circular_in_force("LS/CL/2026/33", TODAY).value is False


def test_rag04_circular_is_not_in_force_before_its_effective_date(rules):
    assert rules.circular_in_force("LS/CL/2026/33", "2026-09-14").value is False
    assert rules.circular_in_force("LS/CL/2026/33", "2026-09-15").value is True
    assert rules.circular_in_force("LS/CL/2026/43", "2026-12-13").value is False
    assert rules.circular_in_force("LS/CL/2026/43", "2026-12-14").value is True


def test_a_circular_lapses_after_its_stated_date(rules):
    assert rules.circular_in_force("LS/CL/2025/17", "2025-09-30").value is True
    assert rules.circular_in_force("LS/CL/2025/17", "2025-10-01").value is False


def test_circular_44_applies_only_to_its_region_class_and_intimation_window(rules):
    flood_kolhapur = _claim(cause="flood_engine", loss_city="Kolhapur", intimation_date="2026-12-15")
    assert rules.circular_in_force("LS/CL/2026/44", TODAY, flood_kolhapur).value is True
    assert rules.circular_in_force("LS/CL/2026/44", TODAY, flood_kolhapur | {"loss_city": "Bengaluru"}).value is False
    assert rules.circular_in_force("LS/CL/2026/44", TODAY, flood_kolhapur | {"cause": "collision"}).value is False
    assert rules.circular_in_force("LS/CL/2026/44", TODAY, flood_kolhapur | {"intimation_date": "2026-11-30"}).value is False
    assert rules.circular_in_force("LS/CL/2026/44", TODAY, flood_kolhapur | {"intimation_date": "2027-01-31"}).value is False
    assert rules.circular_in_force("LS/CL/2026/44", "2026-12-10", flood_kolhapur).value is False


def test_a_north_2_memo_never_applies_to_a_pune_claim(rules):
    pune = _claim(cause="flood_body", loss_city="Pune", intimation_date="2026-12-05")
    delhi = pune | {"loss_city": "Delhi"}
    assert rules.circular_in_force("NR-2/2026/14", TODAY, pune).value is False
    assert rules.circular_in_force("NR-2/2026/14", TODAY, delhi).value is True


def test_an_unknown_circular_is_not_in_force(rules):
    assert rules.circular_in_force("LS/CL/2026/99", TODAY).value is False


# ---------------------------------------------------------------- approval authority

def test_b3_claim_2235_is_for_a_claims_executive(rules, store):
    claim = store.claim("CL-26-0002235")
    r = rules.approver(claim["payable_amount"], claim, TODAY)
    assert r.value == "Claims Executive"
    assert r.extra["executive_limit"] == 150000
    assert any(s.file == "04_Claims_Desk_SOP.docx" and s.locator == "section 5" for s in r.sources)


def test_e1b_claim_3895_payable_109200_needs_a_claims_manager_under_circular_44(rules, store, rates):
    from calc import payable

    claim = store.claim("CL-26-0003895")
    amount = payable("CL-26-0003895", store, rates).amount
    assert abs(amount - 109200) <= 1  # key E1a
    r = rules.approver(amount, claim, TODAY)
    assert r.value == "Claims Manager"
    assert r.extra["executive_limit"] == 100000
    assert "Circular_LS-CL-2026-44_scanned.pdf" in _files(r)


def test_approver_before_circular_44_uses_the_sop_limit(rules, store):
    claim = store.claim("CL-26-0003895")
    r = rules.approver(109200, claim, "2026-12-10")
    assert r.value == "Claims Executive"
    assert r.extra["executive_limit"] == 150000


def test_north_2_memo_raises_the_executive_limit_only_in_north_2(rules):
    delhi = _claim(cause="flood_body", loss_city="Delhi", intimation_date="2026-12-05")
    assert rules.approver(180000, delhi, TODAY).value == "Claims Executive"
    assert rules.approver(180000, delhi | {"loss_city": "Pune"}, TODAY).value == "Claims Manager"


def test_approver_head_of_claims_above_manager_limit_and_for_total_loss(rules):
    assert rules.approver(500001, _claim(), TODAY).value == "Head of Claims"
    assert rules.approver(500000, _claim(), TODAY).value == "Claims Manager"
    assert rules.approver(40000, _claim(), TODAY, total_loss=True).value == "Head of Claims"


def test_approver_matches_the_role_of_every_recorded_approver(rules, store, rates):
    """Every claim with a payable amount and an approver: the rule, on the day of approval, names the role the
    database records for that approver (total losses go to the Head of Claims, calc clause C7)."""
    from calc import payable

    rows = store.conn.execute(
        "SELECT c.*, s.role AS approver_role FROM claims c JOIN staff s ON s.staff_id = c.approver_id"
        " WHERE c.payable_amount IS NOT NULL").fetchall()
    assert len(rows) == 815
    wrong = []
    for row in map(dict, rows):
        total_loss = dict(payable(row["claim_no"], store, rates).steps).get("total loss") == 1
        role = rules.approver(row["payable_amount"], row, row["last_updated"], total_loss=total_loss).value
        if role.lower().replace(" ", "_") != row["approver_role"]:
            wrong.append((row["claim_no"], role, row["approver_role"]))
    assert wrong == []


def test_approver_without_a_payable_amount_gives_no_role(rules):
    r = rules.approver(None, _claim(), TODAY)
    assert r.value is None


# ---------------------------------------------------------------- intimation

def test_d8_claim_2255_is_on_time_under_circular_41(rules, store):
    claim = store.claim("CL-26-0002255")
    r = rules.intimation(claim, store.policy(claim["policy_no"]))
    assert r.extra["days"] == 15
    assert r.value is True
    assert any("Circular_LS-CL-2026-41" in f for f in _files(r))


def test_intimation_days_counts_calendar_days():
    from rules import intimation_days

    assert intimation_days("2026-11-24", "2026-12-09") == 15


def test_a_late_v3_collision_claim_is_not_on_time(rules):
    claim = _claim(loss_date="2026-11-01", intimation_date="2026-11-11")
    r = rules.intimation(claim, {"policy_no": "LS-TEST", "start_date": "2026-05-01"})
    assert r.value is False
    assert r.extra["days"] == 10


@pytest.mark.parametrize("days, on_time", [(2, True), (3, False)])
def test_48_hour_window_on_dates(rules, days, on_time):
    loss = dt.date(2026, 12, 1)
    claim = _claim(loss_date=loss.isoformat(), intimation_date=(loss + dt.timedelta(days=days)).isoformat())
    r = rules.intimation(claim, {"policy_no": "LS-TEST", "start_date": "2026-10-15"})
    assert r.value is on_time


def test_relief_does_not_apply_outside_its_loss_period(rules):
    claim = _claim(cause="flood_engine", loss_city="Satara", loss_date="2026-12-02", intimation_date="2026-12-17")
    r = rules.intimation(claim, {"policy_no": "LS-TEST", "start_date": "2026-06-16"})
    assert r.value is False


# ---------------------------------------------------------------- garages

def test_d4a_g114_is_not_cashless_today(rules):
    r = rules.garage_status("G-114", TODAY)
    assert r.value is False
    assert "bulletin_2026-11-16.md" in _files(r)


def test_d4b_g131_is_cashless_now(rules):
    r = rules.garage_status("G-131", TODAY)
    assert r.value is True
    assert "bulletin_2026-12-07.md" in _files(r)


def test_f3a_g185_was_not_cashless_on_20_august_2026(rules):
    r = rules.garage_status("G-185", "2026-08-20")
    assert r.value is False
    assert "bulletin_2026-08-03.md" in _files(r)


def test_f3b_g185_is_cashless_today(rules):
    r = rules.garage_status("G-185", TODAY)
    assert r.value is True
    assert "07_Network_Garages_as_of_2026-11-01.xlsx" in _files(r)


def test_a_bulletin_correction_moves_the_date(rules):
    assert rules.garage_status("G-220", "2026-06-10").value is False
    assert rules.garage_status("G-220", "2026-06-15").value is True


def test_an_unknown_garage_has_no_status(rules):
    assert rules.garage_status("G-999", TODAY).value is None


# ---------------------------------------------------------------- towing

def test_f1_towing_near_pune_is_2500_under_e07(rules):
    r = rules.towing_limit("Pune", TODAY)
    assert r.value == 2500
    cites = " ".join(_cites(r))
    assert "E-07" in cites and "7.3" in cites


def test_f6_towing_in_mumbai_is_3000_and_proposed_e09_is_ignored(rules):
    r = rules.towing_limit("Mumbai", TODAY)
    assert r.value == 3000
    cites = " ".join(_cites(r))
    assert "7.3" in cites and "1.14" in cites
    assert "E-09" not in cites
    assert rules.towing_limit("Mumbai", "2027-01-02").value == 3000


def test_withdrawn_endorsement_e05_applied_only_while_it_stood(rules):
    assert rules.towing_limit("Pune", "2026-06-30").value == 1500
    assert rules.towing_limit("Pune", "2026-07-10").value == 2000
    assert rules.towing_limit("Pune", "2026-07-20").value == 1500
    assert rules.towing_limit("Pune", "2026-11-01").value == 2500


# ---------------------------------------------------------------- photo assessment limit

def test_f7_collision_photo_limit_today_is_60000_under_circular_43(rules):
    r = rules.photo_limit("collision", TODAY)
    assert r.value == 60000
    assert "Circular_LS-CL-2026-43.pdf" in _files(r)


@pytest.mark.parametrize("on, limit", [
    ("2026-09-14", 50000), ("2026-09-15", 75000), ("2026-10-19", 75000), ("2026-10-20", 50000),
    ("2026-12-13", 50000), ("2026-12-14", 60000),
])
def test_rag04_photo_limit_chain_at_each_boundary(rules, on, limit):
    assert rules.photo_limit("collision", on).value == limit


def test_flood_claim_in_west_3_relief_period_follows_circular_41(rules):
    r = rules.photo_limit("flood", TODAY, city="Satara", loss_date="2026-11-24")
    assert r.value == 50000
    assert any("Circular_LS-CL-2026-41" in f for f in _files(r))


def test_flood_claim_is_not_covered_by_circular_43(rules):
    r = rules.photo_limit("flood", TODAY, city="Mumbai", loss_date="2026-12-10")
    assert r.value == 50000
    assert "Circular_LS-CL-2026-43.pdf" not in _files(r)


# ---------------------------------------------------------------- depreciation

def test_e6a_plastic_under_the_addendum_is_35_percent(rules):
    r = rules.dep_rate({"policy_no": "LS-TEST", "start_date": "2027-01-01"}, "plastic")
    assert r.value == 35
    assert any("Rate_Card_Addendum_RC-2027-01" in f for f in _files(r))


def test_e6b_plastic_for_a_policy_starting_today_is_40_percent_under_v5(rules):
    r = rules.dep_rate({"policy_no": "LS-TEST", "start_date": TODAY}, "plastic")
    assert r.value == 40
    assert "15_Policy_Wording_Private_Car_v5.pdf, page 3, Schedule A" in _cites(r)
    assert not any("Addendum" in f for f in _files(r))


def test_a3_fibreglass_spoiler_is_30_percent(rules):
    assert rules.dep_rate({"policy_no": "LS-TEST", "start_date": "2026-10-27"}, "fibreglass").value == 30


def test_v3_plastic_is_50_percent_and_tyres_stay_50_under_the_addendum(rules):
    assert rules.dep_rate({"policy_no": "LS-TEST", "start_date": "2026-05-01"}, "plastic").value == 50
    assert rules.dep_rate({"policy_no": "LS-TEST", "start_date": "2027-02-01"}, "tyre").value == 50
    assert rules.dep_rate({"policy_no": "LS-TEST", "start_date": "2026-11-01"}, "glass").value == 0


def test_metal_rate_follows_vehicle_age(rules):
    policy = {"policy_no": "LS-TEST", "start_date": "2026-10-27", "registration_date": "2024-06-01"}
    r = rules.dep_rate(policy, "metal", loss_date="2026-12-10")  # 30 completed months
    assert r.value == 15
    assert rules.dep_rate(policy, "metal").value is None  # no loss date, no age


# ---------------------------------------------------------------- labour

def test_e11_painting_at_g180_is_2040(rules, store):
    r = rules.labour_rate("Painting", garage=store.garage("G-180"))
    assert abs(r.value - 2040) <= 1  # key E11
    assert "26_Labour_Rate_Card_2026.xlsx" in _files(r)


def test_labour_rate_by_tier_never_reads_the_superseded_sheet(rules):
    assert rules.labour_rate("Painting", tier=1).value == 3000
    assert rules.labour_rate("painting", tier=3).value == 2040
    assert all("Rates_2025_superseded" not in s.locator for s in rules.labour_rate("Painting", tier=3).sources)


# ---------------------------------------------------------------- grievance

def test_e5_grievance_from_the_9_december_call_is_due_on_23_december_2026(rules):
    year = rules.year_for_weekday(9, 12, "Wednesday")
    assert year.value == 2026
    due = rules.grievance_due(dt.date(year.value, 12, 9))
    assert due.value == dt.date(2026, 12, 23)
    assert "14_Grievance_Redressal_Policy.pdf, page 1, clause R2" in _cites(due)


# ---------------------------------------------------------------- result shape (ruling 5)

def test_every_step_names_its_source_file_and_locator(rules):
    r = rules.towing_limit("Pune", TODAY)
    assert r.steps and all(s.source is None or (s.source.file and s.source.locator) for s in r.steps)
    assert replace(r.sources[0]) == r.sources[0]  # sources are frozen values


# ---------------------------------------------------------------- M5: review rulings on M4

def _bulletin(name, para, *lines):
    from ingest import Chunk

    return Chunk(name, f"para {para}", "\n".join(f"- {line}" for line in lines),
                 {"doc_type": "bulletin", "status": "in_force", "doc_date": name[9:19]})


def test_same_day_suspension_and_reinstatement_the_later_bulletin_file_wins(chunks):
    """Tie-break (M4 review): two events for one garage on the same day. The later bulletin file wins; within one
    bulletin, the later line wins. A repeat in a later bulletin counts as that bulletin's word."""
    from rules import Rules

    sus = "From 15 December 2026, garage G-777 Test Motors Pune is suspended from the cashless network."
    back = "From 15 December 2026, garage G-777 Test Motors Pune is back in the cashless network."
    first, second, third = "bulletin_2026-12-14.md", "bulletin_2026-12-16.md", "bulletin_2026-12-18.md"
    assert Rules(chunks + [_bulletin(first, 3, sus), _bulletin(second, 3, back)], today=TODAY) \
        .garage_status("G-777", TODAY).value is True
    assert Rules(chunks + [_bulletin(first, 3, back), _bulletin(second, 3, sus)], today=TODAY) \
        .garage_status("G-777", TODAY).value is False
    # the input order of the chunks does not matter: the file name decides
    assert Rules(chunks + [_bulletin(second, 3, sus), _bulletin(first, 3, back)], today=TODAY) \
        .garage_status("G-777", TODAY).value is False
    # within one bulletin, the later line wins, and so does a later paragraph
    assert Rules(chunks + [_bulletin(first, 3, sus, back)], today=TODAY).garage_status("G-777", TODAY).value is True
    assert Rules(chunks + [_bulletin(first, 4, sus), _bulletin(first, 3, back)], today=TODAY) \
        .garage_status("G-777", TODAY).value is False
    # a later bulletin that repeats the suspension overrides the reinstatement between them
    assert Rules(chunks + [_bulletin(first, 3, sus), _bulletin(second, 3, back), _bulletin(third, 3, sus)],
                 today=TODAY).garage_status("G-777", TODAY).value is False


def test_metal_rate_with_no_band_for_the_age_is_none_with_a_step(rules):
    """M4 review: a metal band table with no open-ended band gives None and a step, never StopIteration."""
    from rules import Step

    r = rules._metal({"registration_date": "2000-01-01"}, "2026-12-10", [(6, 0), (12, 5)], [], None)
    assert r.value is None
    assert r.steps and "no metal band" in r.steps[-1].text.lower()


def test_labour_rate_for_an_unknown_operation_or_tier_is_none_with_a_step(rules):
    assert rules.labour_rate("Polishing", tier=1).value is None
    r = rules.labour_rate("Painting", tier=7)
    assert r.value is None and r.steps
