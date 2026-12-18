from access import allowed_claim, mask_aadhaar, mask_all, mask_email, mask_phone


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


def test_mask_email_hides_local_part_and_keeps_last_four():
    out = mask_email("Write to karan.bose5@example.com today")
    assert "karan" not in out and "bose5" not in out and "example" not in out
    assert "X" * 19 + ".com" in out
    assert out.startswith("Write to ") and out.endswith(" today")


def test_mask_all_hides_phone_aadhaar_and_email():
    text = "Phone +91 08002 44002, Aadhaar 5832 9071 4426, email karan.bose5@example.com."
    out = mask_all(text)
    for full in ("+91 08002 44002", "08002", "5832", "9071", "karan.bose5@example.com", "karan"):
        assert full not in out
    assert "X4002" in out and "XXXX XXXX 4426" in out and "X.com" in out
