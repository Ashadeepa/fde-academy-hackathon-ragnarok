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
        assert payable(claim_no, store, rates).amount >= 0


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
