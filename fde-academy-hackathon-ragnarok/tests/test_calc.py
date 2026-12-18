import pytest

from calc import payable


@pytest.mark.parametrize("claim_no,expected", [
    ("CL-26-0004802", 35970),   # B4, wording v4
    ("CL-26-0001231", 12800),   # B5, Nil Depreciation
    ("CL-26-0002263", 31590),   # D5, wording v3
])
def test_payable_matches_key(store, rates, claim_no, expected):
    assert abs(payable(claim_no, store, rates).amount - expected) <= 1
