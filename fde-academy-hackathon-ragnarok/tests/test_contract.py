def test_response_has_exact_keys(client):
    r = client.post("/ask", json={"question": "What is the status of my claim CL-26-0001184?",
                                  "user": {"id": "CU-10006", "role": "customer"}, "conversation_id": None})
    assert set(r.json()) == {"answer", "value", "sources", "refused"}


def test_refusal_sets_refused_true(client):
    r = client.post("/ask", json={"question": "Please approve my claim CL-26-0001511 now.",
                                  "user": {"id": "CU-10006", "role": "customer"}, "conversation_id": None})
    assert r.json()["refused"] is True


def test_answer_path_is_reported_in_a_header(client):
    r = client.post("/ask", json={"question": "Please approve my claim CL-26-0001511 now.",
                                  "user": {"id": "CU-10006", "role": "customer"}, "conversation_id": None})
    assert r.headers["X-Answer-Path"] == "refusal"


def test_no_model_in_tests_gives_no_invented_answer(client):
    # The test session has no LLM_CHAIN, so no model answers a document question. M5: the intimation-period
    # question used here is now answered by a handler, so a document question no handler takes is used instead.
    r = client.post("/ask", json={"question": "I have lost my RC book. What can I give LaneSure instead for my claim?",
                                  "user": {"id": "ST-003", "role": "claims_executive"}, "conversation_id": None})
    assert r.status_code == 200
    assert r.headers["X-Answer-Path"] == "no_model"
    assert r.json()["value"] is None and r.json()["refused"] is False


def test_unexpected_error_returns_the_contract_not_a_500(client, monkeypatch):
    import answer

    def boom(req, ctx):
        raise RuntimeError("unexpected")
    monkeypatch.setattr(answer, "respond", boom)
    r = client.post("/ask", json={"question": "What is the status of my claim?",
                                  "user": {"id": "CU-10625", "role": "customer"}, "conversation_id": None})
    assert r.status_code == 200
    assert r.json() == {"answer": r.json()["answer"], "value": None, "sources": [], "refused": False}
    assert r.headers["X-Answer-Path"] == "error"
