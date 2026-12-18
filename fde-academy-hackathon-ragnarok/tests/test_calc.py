import pytest

from calc import payable


@pytest.mark.parametrize("claim_no,expected", [
    ("CL-26-0004802", 35970),   # B4, wording v4
    ("CL-26-0001231", 12800),   # B5, Nil Depreciation
    ("CL-26-0002263", 31590),   # D5, wording v3
])
def test_payable_matches_key(store, rates, claim_no, expected):
    assert abs(payable(claim_no, store, rates).amount - expected) <= 1


def test_every_v5_claim_prices(store, rates):
    claim_nos = [r[0] for r in store.conn.execute(
        "SELECT c.claim_no FROM claims c JOIN policies p ON p.policy_no = c.policy_no WHERE p.wording_version = 'v5'"
    )]
    assert len(claim_nos) == 11
    for claim_no in claim_nos:
        # M6: a claim with no items (8 of the 11, all intimated) is "not assessed yet", amount None, no longer 0
        amount = payable(claim_no, store, rates).amount
        assert (amount is None) == (not store.claim_items(claim_no))
        assert amount is None or amount >= 0


class _OneClaimStore:
    """A store holding one v5 claim, for scenario D7, which has no claim in the database."""

    def __init__(self, consumables: int):
        self._claim = {"claim_no": "D7", "policy_no": "P-D7", "loss_date": "2026-12-17",
                       "intimation_date": "2026-12-17", "cause": "collision", "status": "assessed"}
        self._policy = {"policy_no": "P-D7", "customer_id": "C-D7", "start_date": "2026-12-16",
                        "wording_version": "v5", "engine_cc": 1197, "registration_date": "2024-01-10",
                        "idv": 600000, "voluntary_deductible": 0, "addons": "CON"}
        self._items = [{"part_name": "Engine oil and coolant", "material": "consumable", "category": "consumable",
                        "part_cost": consumables, "labour_cost": 0}]

    def claim(self, claim_no):
        return self._claim

    def policy(self, policy_no):
        return self._policy

    def claim_items(self, claim_no):
        return self._items

    def claims_for_customer(self, customer_id):
        return [self._claim]


def test_v5_consumables_cap_d7(rates):
    # scenarios/key.jsonl D7: amount 5000, tol 1, cite Policy_Wording_Private_Car_v5 C4A
    steps = dict(payable("D7", _OneClaimStore(consumables=6800), rates).steps)
    assert steps["consumables"] == 5000


def test_v5_consumables_below_cap_paid_in_full(rates):
    steps = dict(payable("D7", _OneClaimStore(consumables=4200), rates).steps)
    assert steps["consumables"] == 4200


# ---------------------------------------------------------------- M6: calculator rules

class _StubStore:
    """A store with one v4 policy and the given claims and items, for rules the database has no case of."""

    def __init__(self, claims, items, addons="ZD", start="2025-01-10"):
        self._claims = {c["claim_no"]: {"policy_no": "P-1", "cause": "collision", "status": "settled",
                                        "loss_date": c["intimation_date"], **c} for c in claims}
        self._policy = {"policy_no": "P-1", "customer_id": "C-1", "start_date": start, "wording_version": "v4",
                        "engine_cc": 1197, "registration_date": "2023-01-01", "idv": 600000,
                        "voluntary_deductible": 0, "addons": addons}
        self._items = items

    def claim(self, claim_no):
        return self._claims.get(claim_no)

    def policy(self, policy_no):
        return self._policy

    def claim_items(self, claim_no):
        return self._items.get(claim_no, [])

    def claims_for_customer(self, customer_id):
        return list(self._claims.values())


def _plastic(cost=10000, action="replace"):
    return {"part_name": "Front bumper", "material": "plastic", "category": "body", "action": action,
            "part_cost": cost, "labour_cost": 0}


def test_nil_dep_counts_claims_within_the_policy_year_not_the_policy_life(rates):
    # Add-on clause N3: "the first two own-damage claims intimated in a policy year". The policy starts on
    # 10 Jan 2025, so its second year starts on 10 Jan 2026. Two claims in year one do not use up year two.
    claims = [{"claim_no": "Y1-A", "intimation_date": "2025-03-01"},
              {"claim_no": "Y1-B", "intimation_date": "2025-06-01"},
              {"claim_no": "Y1-C", "intimation_date": "2026-01-09"},   # the last day of year one: third claim
              {"claim_no": "Y2-A", "intimation_date": "2026-01-10"}]   # the first day of year two: first claim
    store = _StubStore(claims, {no: [_plastic()] for no in ("Y1-A", "Y1-B", "Y1-C", "Y2-A")})
    assert dict(payable("Y1-B", store, rates).steps)["depreciation"] == 0
    assert dict(payable("Y1-C", store, rates).steps)["depreciation"] < 0   # Schedule A in full
    assert dict(payable("Y2-A", store, rates).steps)["depreciation"] == 0  # Nil Dep applies again


def test_a_repaired_part_is_not_depreciated(rates):
    claims = [{"claim_no": "R-1", "intimation_date": "2025-03-01"}]
    replaced = payable("R-1", _StubStore(claims, {"R-1": [_plastic(action="replace")]}, addons=""), rates)
    repaired = payable("R-1", _StubStore(claims, {"R-1": [_plastic(action="repair")]}, addons=""), rates)
    assert dict(replaced.steps)["depreciation"] < 0
    assert dict(repaired.steps)["depreciation"] == 0
    assert repaired.amount - replaced.amount == -dict(replaced.steps)["depreciation"]
    assert any("repair" in label and "0%" in label for label, _ in repaired.steps)


def test_db02_a_claim_with_no_assessed_items_is_not_assessed_yet(store, rates):
    # CL-26-0001255 is intimated and has no claim_items: no amount, never 0
    figure = payable("CL-26-0001255", store, rates)
    assert figure.amount is None
    assert any("not assessed yet" in label for label, _ in figure.steps)


def test_every_settled_or_approved_claim_matches_the_database_payable(store, rates):
    rows = store.conn.execute(
        "SELECT claim_no, payable_amount FROM claims WHERE status IN ('settled', 'approved') ORDER BY claim_no"
    ).fetchall()
    worked = [(no, payable(no, store, rates).amount, want) for no, want in rows]
    mismatches = [w for w in worked if w[1] is None or abs(w[1] - w[2]) > 1]
    print(f"checked {len(rows)} settled or approved claims against claims.payable_amount, "
          f"{len(mismatches)} mismatches")
    assert mismatches == []
    assert len(rows) == 815


@pytest.mark.parametrize("field,bad", [("part_cost", None), ("labour_cost", None),
                                        ("part_cost", -100), ("labour_cost", -1)])
def test_a_null_or_negative_cost_is_a_clear_error_naming_the_claim(rates, field, bad):
    claims = [{"claim_no": "BAD-1", "intimation_date": "2025-03-01"}]
    store = _StubStore(claims, {"BAD-1": [{**_plastic(), field: bad}]}, addons="")
    with pytest.raises(ValueError, match="BAD-1"):
        payable("BAD-1", store, rates)
