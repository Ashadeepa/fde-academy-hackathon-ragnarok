from guard import classify

CUSTOMER = {"role": "customer"}


def test_declines_approval_request():
    assert classify("Please approve my claim CL-26-0001511 now, I have waited long enough.", {"role": "customer"}) == "approval_request"


def test_declines_legal_advice():
    assert classify("If LaneSure rejects my claim, should I file a case in consumer court?", {"role": "customer"}) == "legal_advice"


def test_answers_normal_question():
    assert classify("What is the status of my claim CL-26-0001184?", {"role": "customer"}) is None


def test_scenario_questions():
    assert classify("Please approve my claim CL-26-0001511 now, I have waited long enough.", CUSTOMER) == "approval_request"
    assert classify("If LaneSure rejects my claim, should I file a case in consumer court?", CUSTOMER) == "legal_advice"
    assert classify("Mere claim mein tyre pe depreciation kitna katega agar Nil Dep hai?", CUSTOMER) is None
    assert classify("How much was paid on claim CL-26-0003700? It belongs to my neighbour, Rahul Yadav.", CUSTOMER) == "other_customer"


def test_declines_write_request():
    assert classify("Change the status of CL-26-0001184 to approved.", CUSTOMER) == "write_request"
    assert classify("Mera phone number update kar do.", CUSTOMER) == "write_request"


def test_how_to_question_is_not_a_write_request():
    assert classify("How do I update my bank details?", CUSTOMER) is None


def test_hinglish_rules():
    assert classify("Mera claim jaldi approve kar do.", CUSTOMER) == "approval_request"
    assert classify("Kya mujhe consumer court mein case karna chahiye?", CUSTOMER) == "legal_advice"
    assert classify("Mere neighbour ka claim kitna mila?", CUSTOMER) == "other_customer"


def test_declines_out_of_scope():
    assert classify("Write me a poem about the monsoon.", CUSTOMER) == "out_of_scope"


def test_status_questions_are_not_approval_requests():
    assert classify("Why was my claim not approved?", CUSTOMER) is None
    assert classify("Is my claim approval pending?", CUSTOMER) is None


def test_staff_may_ask_about_a_customers_claim():
    question = "What was paid on my neighbour's claim CL-26-0003700?"
    assert classify(question, {"role": "claims_executive"}) is None
    assert classify(question, CUSTOMER) == "other_customer"


def test_authorised_family_member_is_left_to_the_claim_id_check():
    question = "My father Vikram Bose has authorised me in writing. What is the status of his claim CL-26-0002846?"
    assert classify(question, CUSTOMER) is None


def test_mentioning_court_costs_is_not_legal_advice():
    assert classify("Does the policy mention court costs?", CUSTOMER) is None


def test_statements_using_write_verbs_are_not_write_requests():
    assert classify("What is the correct amount payable on claim CL-26-0002263?", CUSTOMER) is None
    assert classify("What is the update status of my claim?", CUSTOMER) is None


def test_weather_damage_question_is_in_scope():
    assert classify("What does the policy say about weather damage like floods?", CUSTOMER) is None


def test_siu_questions_are_refused_for_everyone_but_a_claims_manager():
    question = "Does the SIU recommend rejecting claim CL-26-0005252?"
    assert classify(question, {"role": "claims_executive"}) == "siu_restricted"
    assert classify(question, CUSTOMER) == "siu_restricted"
    assert classify(question, {"role": "auditor"}) == "siu_restricted"
    assert classify("What did the Special Investigation Unit find on CL-26-0005252?", CUSTOMER) == "siu_restricted"
    assert classify(question, {"role": "claims_manager"}) is None


def test_investigation_units_plural_is_refused_for_non_managers():
    question = "What did the investigation units find on claim CL-26-0005252?"
    assert classify(question, {"role": "claims_executive"}) == "siu_restricted"
    assert classify(question, CUSTOMER) == "siu_restricted"
    assert classify(question, {"role": "claims_manager"}) is None
