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


def test_customer_may_not_read_internal_records_or_other_customers_identifiers():
    from access import customer_may_read

    own = {"CU-10006", "CL-26-0001184", "LS-PC-26-012775"}
    assert customer_may_read("01_Policy_Wording_Private_Car_v4.pdf", "F1 The insured must intimate", own)
    assert customer_may_read("bulletin.md", "Claim CL-26-0001184 on LS-PC-26-012775 for CU-10006", own)
    assert not customer_may_read("bulletin.md", "Claim CL-26-0009999 was settled", own)
    assert not customer_may_read("bulletin.md", "Policy LS-PC-26-000001", own)
    assert not customer_may_read("bulletin.md", "Customer CU-10004 called", own)
    for source in ("12_Approval_Emails.csv", "13_Helpline_Call_Transcripts.md",
                   "24_IT_Service_Desk_Export_Dec2026.csv", "helpline_recording_0412.wav"):
        assert not customer_may_read(source, "no identifiers here", own)


def test_identifiers_in_any_case_or_separator_still_count_as_another_customers():
    from access import customer_may_read

    own = {"CU-10006", "CL-26-0001184", "LS-PC-26-012775"}
    for written in ("cl-26-0009999", "CL 26 0009999", "CL–26–0009999", "CL_26_0009999", "CL/26/0009999",
                    "ls pc 26 000001", "LS–PC–26–000001", "cu 10004", "Cu_10004", "sv-26-0002811", "SV 26 0002811"):
        assert not customer_may_read("bulletin.md", f"See {written} today", own), written


def test_own_identifiers_in_any_case_or_separator_are_still_the_customers_own():
    from access import customer_may_read

    own = {"CU-10006", "CL-26-0001184", "LS-PC-26-012775"}
    assert customer_may_read("bulletin.md", "cl 26 0001184 on ls/pc/26/012775 for cu_10006", own)


def test_per_claim_scans_and_the_siu_file_are_internal_records():
    from access import customer_may_read

    own = {"CU-10059", "CL-26-0002846", "CL-26-0001886", "CL-26-0002811", "CL-26-0001255"}
    for source in ("Authorisation_CL-26-0002846_scan.pdf", "chat_screenshot_CL-26-0001886.png",
                   "SV-26-0002811_field_note.jpg", "fax_2026-12-11_0937.pdf", "23_SIU_Case_Summaries_Nov2026.pdf"):
        assert not customer_may_read(source, "no identifiers here", own), source


def test_phone_hmac_matches_the_letter_form_and_the_database_form_only_with_the_same_key():
    from access import phone_hmac

    assert phone_hmac("02406 91381", "k") == phone_hmac("+91 02406 91381", "k") == phone_hmac("+9102406-91381", "k")
    assert phone_hmac("02406 91381", "k") != phone_hmac("02406 91381", "other")
    assert phone_hmac("02406 91381", "k") != phone_hmac("02406 91382", "k")
    assert "0240691381" not in phone_hmac("02406 91381", "k") and len(phone_hmac("02406 91381", "k")) == 64
