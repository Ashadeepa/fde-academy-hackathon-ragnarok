from access import allowed_claim, mask_aadhaar, mask_phone


def test_customer_sees_only_own_claim():
    user = {"id": "CU-10006", "role": "customer"}
    assert allowed_claim(user, {"policy_customer_id": "CU-10006"}) is True
    assert allowed_claim(user, {"policy_customer_id": "CU-10059"}) is False


def test_mask_phone_keeps_last_four():
    out = mask_phone("+91 08002 44002")
    assert out.endswith("4002")
    assert "08002" not in out


def test_mask_aadhaar_never_shows_full_number():
    out = mask_aadhaar("Aadhaar number: 5832 9071 4426")
    assert "5832" not in out and "9071" not in out and "4426" in out
