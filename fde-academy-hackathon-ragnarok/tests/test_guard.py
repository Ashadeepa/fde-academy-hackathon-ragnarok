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
    assert classify("What was paid on his claim CL-26-0003700?", {"role": "claims_executive"}) is None
    assert classify("What was paid on his claim CL-26-0003700?", CUSTOMER) == "other_customer"
