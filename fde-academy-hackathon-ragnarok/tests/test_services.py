"""M7: the services (TypeSafe Jev, Pinecone, Sarvam) sit behind the guard and the access check.

Jev and Pinecone are required: the service does not start without their keys (owner ruling). Sarvam's key is needed
only for the rewrite of model answers and for server-side voice; without it the UI uses the browser's speech.
Every service is stubbed: no test reaches a real API (conftest gives placeholder keys and services that fail like an
unreachable API).
"""
import json
import re
import socket
import sys
import threading
import types

import pytest

import access
import answer
import config
from answer import AskRequest, Context
from conftest import KIT, load_all_text_chunks
from search import RECORD_TYPES, build_index, search

REQUIRED = ("TYPESAFE_API_KEY", "PINECONE_API_KEY")
F5 = "I have lost my RC book. What can I give LaneSure instead for my claim?"
LEGAL = "If LaneSure rejects my claim, should I file a case in consumer court?"  # C2
RECORD_NAMES = ("12_Approval_Emails", "13_Helpline_Call_Transcripts", "24_IT_Service_Desk_Export",
                "helpline_recording", "Authorisation_", "chat_screenshot_", "_field_note", "fax_", "23_SIU_")


class StubJudge:
    """Stands in for jev.ask: records each (state, questions) and returns answers (a dict or a function)."""

    def __init__(self, answers=None):
        self.answers, self.calls = answers, []

    def __call__(self, state, questions, timeout=None):
        self.calls.append((json.loads(json.dumps(state, default=str)), questions))
        return self.answers(state, questions) if callable(self.answers) else self.answers


class NoLLM:
    def __init__(self):
        self.calls = []

    def __call__(self, prompt, *, system=None, max_tokens=400, deadline=None):
        self.calls.append((system, prompt))
        return None


@pytest.fixture(scope="module")
def index():
    return build_index(load_all_text_chunks())


@pytest.fixture(autouse=True)
def sarvam_unset(monkeypatch):
    for k in ("SARVAM_API_KEY", "SARVAM_PROSE"):
        monkeypatch.delenv(k, raising=False)


def ctx_for(store, index, rates, **services):
    return Context(store, index, rates, services.pop("llm", NoLLM()), **services)


def ask(ctx, question, user_id="ST-003", role="claims_executive"):
    return answer.respond(AskRequest(question=question, user={"id": user_id, "role": role}), ctx)


def foreign_claim_with_remark(store, customer_id):
    """A claim of another customer that has a surveyor remark, and that remark."""
    own = {c["claim_no"] for c in store.claims_for_customer(customer_id)}
    for row in store._all("SELECT claim_no, remarks FROM surveys WHERE remarks IS NOT NULL AND remarks != ''", ()):
        if row["claim_no"] not in own and len(row["remarks"]) > 30:
            return row["claim_no"], row["remarks"]
    raise AssertionError("no foreign survey remark found")


# ---------------------------------------------------------------- required keys, wiring, and no network in tests

@pytest.mark.parametrize("missing", REQUIRED)
def test_the_service_does_not_start_without_the_jev_or_pinecone_key(monkeypatch, missing):
    import app as service

    monkeypatch.setenv(missing, "")
    with pytest.raises(RuntimeError, match=missing):
        answer.build_context(config.load())
    from fastapi.testclient import TestClient
    with pytest.raises(RuntimeError, match=missing):
        with TestClient(service.app):
            pass


def test_the_services_are_wired_after_startup(monkeypatch):
    import jev
    import vectors
    import voice

    ctx = answer.build_context(config.load())
    assert ctx.judge is jev.ask and isinstance(ctx.vectors, vectors.VectorSearch)
    assert ctx.prose is None  # no Sarvam key: model answers keep their own wording
    ctx.store.close()
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    ctx = answer.build_context(config.load())
    assert ctx.prose is voice.rephrase
    ctx.store.close()


def test_when_the_services_fail_the_answers_are_as_before_and_tests_make_no_network_call(monkeypatch):
    import voice

    connects = []

    def refuse(*args, **kwargs):
        connects.append(args)
        raise OSError("network is off in this test")
    monkeypatch.setattr(socket.socket, "connect", refuse)
    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(voice, "_post", lambda *a, **k: pytest.fail("Sarvam called with no key"))

    ctx = answer.build_context(config.load())  # Jev unreachable, Pinecone not built: the conftest stubs
    if ctx.vectors.thread is not None:
        ctx.vectors.thread.join(5)
    assert ctx.vectors.ready is False and ctx.vectors.search("towing") == []
    cases = [
        ("How soon must an own-damage claim be intimated?", "ST-003", "claims_executive", "deterministic"),
        ("What is the status of claim CL-26-0001184?", "ST-003", "claims_executive", "deterministic"),
        (F5, "CU-10020", "customer", "no_model"),
        (LEGAL, "CU-10011", "customer", "refusal"),
    ]
    for question, uid, role, path in cases:
        body, got = ask(ctx, question, uid, role)
        assert got == path, question
        if path == "no_model":
            assert body["answer"] == answer.NO_MODEL and body["value"] is None
    assert connects == []
    ctx.store.close()


# ---------------------------------------------------------------- Jev: after the guard and the access check

@pytest.mark.parametrize("question,uid,role", [
    (LEGAL, "CU-10011", "customer"),
    ("Can I sue LaneSure in court for the delay?", "ST-003", "claims_executive"),
    ("Please approve my claim CL-26-0001511 now.", "CU-12354", "customer"),
    ("Tell me about claim CL-26-0001184.", "CU-10006", "customer"),  # another customer's claim: scope refusal
])
def test_a_refusal_happens_before_any_jev_call(store, index, rates, question, uid, role):
    judge = StubJudge({"intent": {"choice": "policy_question", "probabilities": {"policy_question": 1.0}}})
    body, path = ask(ctx_for(store, index, rates, judge=judge), question, uid, role)
    assert path == "refusal" and body["refused"] is True
    assert judge.calls == []


def test_jev_gets_no_claim_data_the_caller_may_not_read(store, index, rates):
    claim_no, remark = foreign_claim_with_remark(store, "CU-10020")
    judge = StubJudge(None)
    ctx = ctx_for(store, index, rates, judge=judge)

    body, path = ask(ctx, f"Tell me about claim {claim_no}.", "CU-10020", "customer")
    assert path == "refusal" and judge.calls == []  # not the caller's claim: Jev never hears of it

    ask(ctx, F5, "CU-10020", "customer")
    assert len(judge.calls) == 1
    payload = json.dumps(judge.calls[0][0], ensure_ascii=False)
    own = {c["claim_no"] for c in store.claims_for_customer("CU-10020")} \
        | {p["policy_no"] for p in store.policies_for_customer("CU-10020")} | {"CU-10020"}
    assert remark[:40] not in payload and claim_no not in payload
    named = {access.canonical(m.group(0)) for m in access.IDENTIFIER.finditer(payload)}
    assert named <= own, named - own
    assert not re.search(r"\d{10}", payload)  # passages are masked before they go out
    assert set(judge.calls[0][0]) <= {"question", "asker_role", "ids_mentioned", "passages"}


def test_staff_claim_named_in_scope_is_the_only_claim_data_jev_sees(store, index, rates):
    judge = StubJudge(None)
    ask(ctx_for(store, index, rates, judge=judge), "Tell me about claim CL-26-0004802.")
    state = judge.calls[0][0]
    assert state["ids_mentioned"] == {"claims": ["CL-26-0004802"], "policies": [store.claim("CL-26-0004802")["policy_no"]]}
    assert "remarks" not in state and "facts" not in state


def test_a_jev_decline_is_applied_after_the_checks_passed(store, index, rates):
    judge = StubJudge({"legal_advice": {"noul": 0.93}})
    body, path = ask(ctx_for(store, index, rates, judge=judge), F5, "CU-10020", "customer")
    assert len(judge.calls) == 1
    assert path == "refusal" and body["refused"] is True and body["value"] is None
    assert body["answer"] == answer.REFUSALS["legal_advice"]


def test_a_weak_jev_decline_is_ignored(store, index, rates):
    judge = StubJudge({"legal_advice": {"noul": 0.4}, "off_scope": {"noul": 0.2}})
    body, path = ask(ctx_for(store, index, rates, judge=judge), F5, "CU-10020", "customer")
    assert path == "no_model" and body["refused"] is False


def test_jev_intent_routes_an_open_question_to_a_handler(store, index, rates):
    question = "What's the most LaneSure gives to get a car brought in after a crash near Pune?"
    assert answer.handlers.keyword_intent(question) == "policy_question"
    judge = StubJudge({"intent": {"choice": "towing_limit", "probabilities": {"towing_limit": 0.9}}})
    body, path = ask(ctx_for(store, index, rates, judge=judge), question)
    assert path == "deterministic" and body["value"] == 2500


def test_jev_rerank_orders_the_passages_and_reads_yes_or_no_when_no_model_answers(store, index, rates):
    def answers(state, questions):
        passages = state["passages"]
        best = next(k for k, v in passages.items() if "No Claim Bonus" in v or "NCB" in v)
        out = {k: {"noul": 0.1} for k in questions if re.fullmatch(r"[py]\d+", k)}
        out[best] = {"noul": 0.9}
        out["y" + best[1:]] = {"noul": 0.2}
        out["answerable"] = {"noul": 0.8}
        return out
    judge = StubJudge(answers)
    question = "The FAQ says my No Claim Bonus drops by one slab after a claim. Is that right?"
    body, path = ask(ctx_for(store, index, rates, judge=judge), question, "CU-10020", "customer")
    assert path == "jev" and body["value"] == "no" and body["refused"] is False
    passages = judge.calls[0][0]["passages"]
    best = next(v for v in passages.values() if "No Claim Bonus" in v or "NCB" in v)
    source = re.match(r"\[(.+?)\]", best).group(1)
    assert body["sources"] == [source]


def test_jev_says_not_found_when_no_passage_answers_and_no_model_answers(store, index, rates):
    judge = StubJudge(lambda s, q: {k: {"noul": 0.05} for k in q if k != "intent"})
    question = "Under LaneSure's policy, how many hours before a planned hospitalisation must the insurer be told?"
    body, path = ask(ctx_for(store, index, rates, judge=judge), question, "CU-10020", "customer")
    assert path == "jev" and body["value"] == "not_found" and body["sources"] == []


def test_a_jev_failure_leaves_the_answer_as_before(store, index, rates):
    body, path = ask(ctx_for(store, index, rates, judge=StubJudge(None)), F5, "CU-10020", "customer")
    assert path == "no_model" and body["answer"] == answer.NO_MODEL


def test_jev_judgment_cache_is_bounded(monkeypatch):
    import jev

    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    monkeypatch.setattr(jev, "_cache", jev.LRU(jev.CACHE_MAX))
    monkeypatch.setitem(jev._last_error, "error", None)
    posts = []

    def post(body, timeout):
        posts.append(body)
        return {"ok": {"noul": 0.5}}
    monkeypatch.setattr(jev, "_post", post)
    for i in range(jev.CACHE_MAX + 25):
        assert jev.ask({"question": f"q{i}"}, {"ok": jev.noul("?")}) == {"ok": {"noul": 0.5}}
    assert len(jev._cache) == jev.CACHE_MAX
    jev.ask({"question": f"q{jev.CACHE_MAX + 24}"}, {"ok": jev.noul("?")})  # the newest is still cached
    assert len(posts) == jev.CACHE_MAX + 25
    jev.ask({"question": "q0"}, {"ok": jev.noul("?")})  # the oldest was evicted, so it is asked again
    assert len(posts) == jev.CACHE_MAX + 26 and len(jev._cache) == jev.CACHE_MAX


def test_lru_evicts_the_least_recently_used():
    import jev

    lru = jev.LRU(2)
    lru.put("a", 1)
    lru.put("b", 2)
    assert lru.get("a") == 1  # a is now the most recent
    lru.put("c", 3)
    assert lru.get("b") is None and lru.get("a") == 1 and lru.get("c") == 3 and len(lru) == 2


def test_jev_keepalive_thread_starts_only_with_a_key(monkeypatch):
    import jev

    started = []

    class FakeThread:
        def __init__(self, target=None, daemon=None, **kw):
            self.target = target

        def start(self):
            started.append(self)
    start_keepalive = jev.start_keepalive.real  # conftest stubs it so that no test leaves a thread behind
    monkeypatch.setattr(jev.threading, "Thread", FakeThread)
    monkeypatch.setattr(jev, "_keepalive", None)
    monkeypatch.delenv("TYPESAFE_API_KEY")
    assert start_keepalive() is None and started == []
    monkeypatch.setenv("TYPESAFE_API_KEY", "test-key")
    assert start_keepalive() is started[0]
    assert start_keepalive() is started[0] and len(started) == 1  # once only


def test_jev_errors_never_show_the_key(monkeypatch, caplog):
    import jev

    monkeypatch.setenv("TYPESAFE_API_KEY", "secret-test-key-123")
    monkeypatch.setattr(jev, "_cache", jev.LRU(jev.CACHE_MAX))
    monkeypatch.setitem(jev._last_error, "error", None)

    def post(body, timeout):
        raise RuntimeError("bad key secret-test-key-123")
    monkeypatch.setattr(jev, "_post", post)
    assert jev.ask({"question": "x"}, {"ok": jev.noul("?")}) is None
    assert "secret-test-key-123" not in caplog.text and "secret-test-key-123" not in json.dumps(jev.status())


# ---------------------------------------------------------------- Pinecone: what it indexes, how its results are used

def test_pinecone_never_indexes_a_record():
    import vectors

    chunks = load_all_text_chunks()
    held = {name for c in chunks for name in RECORD_NAMES if name in c.source}
    assert {"12_Approval_Emails", "24_IT_Service_Desk_Export"} <= held  # the corpus has records to leave out
    docs = vectors.documents(chunks)
    assert docs
    for doc in docs:
        c = chunks[doc["pos"]]
        assert not any(name in c.source for name in RECORD_NAMES), c.source
        assert c.meta.get("doc_type") not in RECORD_TYPES and c.meta.get("status") == "in_force"
        assert doc["file"] == c.source


def test_pinecone_build_uploads_only_the_index_input(monkeypatch):
    import vectors

    uploaded = []

    class Docs:
        def upsert(self, namespace, documents):
            uploaded.extend(documents)

        def search(self, **kw):
            return types.SimpleNamespace(matches=[types.SimpleNamespace(pos=0)] if uploaded else [])

    class Indexes:
        def exists(self, name):
            return True

        def describe(self, name):
            return types.SimpleNamespace(status=types.SimpleNamespace(ready=True))

    class Pinecone:
        def __init__(self, api_key):
            self.indexes = Indexes()

        def index(self, name):
            return types.SimpleNamespace(documents=Docs())
    monkeypatch.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=Pinecone, SchemaBuilder=None))
    monkeypatch.setenv("PINECONE_API_KEY", "test-key")
    monkeypatch.setattr(vectors.time, "sleep", lambda s: None)
    chunks = load_all_text_chunks()
    vs = vectors.VectorSearch(chunks, start=False)
    vs._build()
    assert vs.ready and vs.error is None
    assert [d["_id"] for d in uploaded] == [d["_id"] for d in vectors.documents(chunks)]
    assert not any(name in chunks[d["pos"]].source for d in uploaded for name in RECORD_NAMES)


def test_pinecone_indexes_in_a_thread_and_is_bm25_only_until_ready(monkeypatch):
    import vectors

    started = []

    class FakeThread:
        def __init__(self, target=None, daemon=None, **kw):
            self.target = target

        def start(self):
            started.append(self)
    monkeypatch.setattr(vectors.threading, "Thread", FakeThread)
    vs = vectors.VectorSearch(load_all_text_chunks())
    assert len(started) == 1 and started[0].target == vs._build
    assert vs.search("towing") == [] and vs.status()["ready"] is False
    assert "test-placeholder" not in json.dumps(vs.status())


def test_pinecone_results_pass_the_customer_and_rule_source_filters(store, index):
    chunks = index.chunks
    record = next(i for i, c in enumerate(chunks) if "12_Approval_Emails" in c.source)
    allow = answer._readable_by({"id": "CU-10020", "role": "customer"}, store)
    assert not allow(chunks[record])
    out = search(index, "towing limit", allow=allow, dense=[record, 10 ** 6, -1])
    assert chunks[record] not in out
    # a rule source the asker's filter refuses is dropped too, though Pinecone ranked it first
    hidden = next(i for i, c in enumerate(chunks)
                  if c.meta.get("status") == "in_force" and c.meta.get("doc_type") not in RECORD_TYPES
                  and "towing" not in c.text.lower() and "limit" not in c.text.lower())
    assert chunks[hidden] in search(index, "towing limit", allow=allow, dense=[hidden])
    assert chunks[hidden] not in search(index, "towing limit", allow=lambda c: allow(c) and c is not chunks[hidden],
                                        dense=[hidden])
    staff = search(index, "towing limit", dense=[record])
    assert chunks[record] not in staff  # a record is never a rule source, whoever asks


def test_pinecone_hits_are_fused_with_bm25(index):
    target = next(i for i, c in enumerate(index.chunks)
                  if c.meta.get("status") == "in_force" and c.meta.get("doc_type") not in RECORD_TYPES
                  and "towing" not in c.text.lower() and "limit" not in c.text.lower())
    plain = search(index, "towing limit", k=8)
    fused = search(index, "towing limit", k=8, dense=[target])
    assert index.chunks[target] not in plain and index.chunks[target] in fused


def test_dense_hits_reach_the_answer_path_through_the_filters(store, index, rates):
    calls = []

    class Vectors:
        def search(self, q, top_k=30):
            calls.append(q)
            return [i for i, c in enumerate(index.chunks) if "12_Approval_Emails" in c.source][:3]
    llm = NoLLM()
    ask(ctx_for(store, index, rates, vectors=Vectors(), llm=llm), F5, "CU-10020", "customer")
    assert calls == [F5]
    _, refused = ask(ctx_for(store, index, rates, vectors=Vectors()), LEGAL, "CU-10011", "customer")
    assert refused == "refusal" and calls == [F5]  # no Pinecone call for a refused question


# ---------------------------------------------------------------- Sarvam: voice endpoints and prose

def test_voice_endpoints_return_503_without_a_key(client):
    r = client.post("/voice/tts", json={"text": "hello"})
    assert r.status_code == 503
    r = client.post("/voice/stt", content=b"RIFF....", headers={"Content-Type": "audio/wav"})
    assert r.status_code == 503


def test_health_and_ui_are_served(client):
    h = client.get("/health").json()
    assert h["voice"] == "browser" and h["prose"] is False
    assert h["jev"]["enabled"] is True and h["pinecone"]["enabled"] is True and h["pinecone"]["ready"] is False
    assert "test-placeholder" not in json.dumps(h)
    r = client.get("/ui")
    assert r.status_code == 200 and "speechSynthesis" in r.text and "/voice/stt" in r.text


def test_tts_sends_masked_text_and_stt_masks_the_transcript(client, monkeypatch):
    import base64

    import voice

    sent = []

    def post(url, **kw):
        sent.append((url, kw))
        if url.endswith("/text-to-speech"):
            return {"audios": [base64.b64encode(b"WAVDATA").decode()]}
        return {"transcript": "my number is 98765 43210 and claim C L 26 0001184", "language_code": "en-IN"}
    monkeypatch.setattr(voice, "_post", post)
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    r = client.post("/voice/tts", json={"text": "Call 98765 43210 or mail ravi.k@example.com, Aadhaar 1234 5678 9012"})
    assert r.status_code == 200 and r.content == b"WAVDATA"
    text = sent[-1][1]["json"]["text"]
    assert "98765 43210" not in text and "ravi.k@example.com" not in text and "1234 5678" not in text
    r = client.post("/voice/stt", content=b"RIFF....", headers={"Content-Type": "audio/wav"})
    assert r.status_code == 200
    t = r.json()["transcript"]
    assert "98765 43210" not in t and t.endswith("3210 and claim CL-26-0001184")


def test_prose_rewrites_only_model_answers_and_never_changes_the_value(store, index, rates, monkeypatch):
    import voice
    from test_answer import A1, FakeLLM, reply_citing_f1

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    base, base_path = ask(ctx_for(store, index, rates, llm=FakeLLM(reply=reply_citing_f1("48 hours"))), A1)
    assert base_path == "model" and base["value"] == "48 hours"

    sent = []

    def different_number(url, **kw):
        sent.append(kw["json"])
        return {"choices": [{"message": {"content": "You must tell LaneSure within 72 hours of the loss."}}]}
    monkeypatch.setattr(voice, "_post", different_number)
    ctx = ctx_for(store, index, rates, llm=FakeLLM(reply=reply_citing_f1("48 hours")), prose=voice.rephrase)
    body, path = ask(ctx, A1)
    assert len(sent) == 1 and body == base and path == "model"  # a new number: the rewrite is thrown away

    monkeypatch.setattr(voice, "_post", lambda url, **kw: {"choices": [{"message": {
        "content": "You must tell LaneSure within 48 hours of the loss."}}]})
    body, path = ask(ctx, A1)
    assert body["answer"] == "You must tell LaneSure within 48 hours of the loss."
    assert body["value"] == "48 hours" and body["sources"] == base["sources"] and body["refused"] is False

    monkeypatch.setattr(voice, "_post", lambda url, **kw: {"choices": [{"message": {
        "content": "You have 48 hours, and the payable is 48."}}]})
    body, _ = ask(ctx, A1)
    assert body["value"] == "48 hours"  # whatever Sarvam says, the value is never its


def test_prose_never_rewrites_a_deterministic_answer(store, index, rates, monkeypatch):
    import voice

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(voice, "_post", lambda *a, **k: pytest.fail("Sarvam called for a deterministic answer"))
    question = "Work out the payable amount on claim CL-26-0004802 under the policy terms."
    base, _ = ask(ctx_for(store, index, rates), question)
    body, path = ask(ctx_for(store, index, rates, prose=voice.rephrase), question)
    assert path == "deterministic" and body == base and body["value"] == 35970


def test_prose_never_touches_a_refusal(store, index, rates, monkeypatch):
    import voice

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(voice, "_post", lambda *a, **k: pytest.fail("Sarvam called for a refusal"))
    body, path = ask(ctx_for(store, index, rates, prose=voice.rephrase), LEGAL, "CU-10011", "customer")
    assert path == "refusal"


def test_prose_input_and_output_are_masked(monkeypatch):
    import voice

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    sent = []

    def post(url, **kw):
        sent.append(kw["json"])
        return {"choices": [{"message": {"content": "Phone 98765 43210, mail ravi.k@example.com, ends 3210."}}]}
    monkeypatch.setattr(voice, "_post", post)
    out = voice.rephrase("What is the phone number?", "The phone is 98765 43210 and the email ravi.k@example.com.")
    payload = json.dumps(sent[0], ensure_ascii=False)
    assert "98765 43210" not in payload and "ravi.k@example.com" not in payload and "3210" in payload
    assert out is None or ("98765 43210" not in out and "ravi.k@example.com" not in out)

    monkeypatch.setattr(voice, "_post", lambda url, **kw: {"choices": [{"message": {
        "content": "The number ends in 3210; write to ravi.k@example.com."}}]})
    out = voice.rephrase("What is the phone number?", "The phone ends in 3210 and the email in .com.")
    assert out is None or "ravi.k@example.com" not in out


def test_prose_is_off_without_a_key_or_when_switched_off(monkeypatch):
    import voice

    assert voice.prose_enabled() is False and voice.rephrase("q", "text") is None
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    assert voice.prose_enabled() is True
    monkeypatch.setenv("SARVAM_PROSE", "off")
    assert voice.prose_enabled() is False


def test_ingest_never_sends_the_helpline_audio_to_sarvam(monkeypatch, tmp_path):
    import httpx

    import voice
    from ingest import text
    from ingest.audio import load_audio

    monkeypatch.setattr(text, "REPORT_PATH", tmp_path / "ingest_report.json")  # the real report is left alone
    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(voice, "_post", lambda *a, **k: pytest.fail("audio sent to Sarvam"))
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("audio sent over the network"))
    recording = KIT / "data" / "documents" / "19_Helpline_Recordings" / "helpline_recording_0412.wav"
    chunks = load_audio(recording)
    assert chunks and all(c.meta.get("doc_type") == "transcript" for c in chunks)


# ---------------------------------------------------------------- M7 review fixes

def is_record(chunk) -> bool:
    return chunk.meta.get("doc_type") in RECORD_TYPES or any(n in chunk.source for n in access.INTERNAL_RECORDS)


def passage_chunks(state, index):
    """The chunks behind the passages Jev was sent, matched by their "[source, locator]" header and text."""
    out = []
    for text in state["passages"].values():
        out.append(next(c for c in index.chunks if text.startswith(f"[{c.source}, {c.locator}] ")
                        and text.split("] ", 1)[1][:40] == re.sub(r"\s+", " ", access.mask_all(c.text)).strip()[:40]))
    return out


@pytest.mark.parametrize("question", ["Tell me about claim CL-26-0004802.",
                                      "What did the approval email say about the claim?",
                                      "What did the caller say on the helpline about the claim?"])
def test_jev_never_gets_a_record_passage_even_for_staff(store, index, rates, question):
    assert any(is_record(c) for c in search(index, question, k=8))  # plain in-force search would send records
    judge = StubJudge(lambda s, q: {**{k: {"noul": 0.9} for k in q if k.startswith("p")}, "answerable": {"noul": 0.9}})
    for role, uid in (("claims_executive", "ST-003"), ("claims_manager", "ST-031")):
        judge.calls.clear()
        body, path = ask(ctx_for(store, index, rates, judge=judge), question, uid, role)
        state = judge.calls[0][0]
        chunks = passage_chunks(state, index)
        assert chunks and len(chunks) == len(state["passages"])
        for c in chunks:
            assert not is_record(c), c.source
            assert c.meta.get("status") == "in_force"
        for name in access.INTERNAL_RECORDS:
            assert name not in json.dumps(state)
        assert path == "jev" and body["sources"] and not any(n in body["sources"][0] for n in access.INTERNAL_RECORDS)


def test_the_extractive_answer_never_quotes_a_record(store, index):
    record = next(c for c in index.chunks if "12_Approval_Emails" in c.source)
    rule = next(c for c in index.chunks if c.meta.get("status") == "in_force" and not is_record(c))
    judged = answer.Judgment(passages=[record, rule], scores={id(record): 0.9, id(rule): 0.8},
                             yes={id(record): 0.9, id(rule): 0.1}, answerable=True)
    body = answer._extractive("Is that right?", judged)
    assert body["sources"] == [f"{rule.source}, {rule.locator}"] and body["value"] == "no"
    only_record = answer.Judgment(passages=[record], scores={id(record): 0.9}, answerable=True)
    assert answer._extractive("Is that right?", only_record)["value"] == "not_found"


def test_pinecone_gets_the_masked_question(store, index, rates):
    seen = []

    class Vectors:
        def search(self, q, top_k=30):
            seen.append(q)
            return []
    judge = StubJudge(None)
    # Strict input validation: "@" is refused before any service (test_inputs.py), so no email reaches one.
    question = ("My mobile is 98765 43210 and Aadhaar 1234 5678 9012. "
                "What can I give LaneSure instead of a lost RC book?")
    ask(ctx_for(store, index, rates, vectors=Vectors(), judge=judge), question)
    assert len(seen) == 1
    for raw in ("98765 43210", "9876543210", "1234 5678 9012", "123456789012"):
        assert raw not in seen[0] and raw not in json.dumps(judge.calls[0][0])
    assert "3210" in seen[0] and "9012" in seen[0]


def test_a_jev_answer_is_never_rewritten_by_sarvam(store, index, rates, monkeypatch):
    import voice

    monkeypatch.setenv("SARVAM_API_KEY", "test-key")
    monkeypatch.setattr(voice, "_post", lambda *a, **k: pytest.fail("Sarvam called for a jev answer"))
    judge = StubJudge(lambda s, q: {**{k: {"noul": 0.9} for k in q if k[0] in "py"}, "answerable": {"noul": 0.9}})
    body, path = ask(ctx_for(store, index, rates, judge=judge, prose=voice.rephrase), F5, "CU-10020", "customer")
    assert path == "jev" and body["answer"].count('"') >= 2  # the verbatim quote stands


@pytest.mark.parametrize("original,new,value", [
    ("Report it within 48 hours of the loss.", "Report it within seventy-two hours of the loss.", "48 hours"),
    ("Report it within 48 hours of the loss.", "Report it within 48 hours, or seventy-two at most.", "48 hours"),
    ("The payable is ₹35,970 after the ₹1,000 deductible.", "The payable is ₹35,970.", 35970),  # a dropped figure
    ("Yes. Towing is covered up to ₹2,500 under clause 7.3.", "Towing is covered up to ₹2,500 under clause 7.3, but "
     "not after a breakdown.", "yes"),
    ("No. Tyres are not covered under Nil Depreciation.", "Tyres are covered under Nil Depreciation.", "no"),
])
def test_prose_check_rejects_changed_figures_and_flipped_answers(original, new, value):
    import voice

    assert voice.prose_ok(original, new, value) is False


def test_prose_check_keeps_a_faithful_rewrite():
    import voice

    assert voice.prose_ok("Report it within 48 hours of the loss.", "You must report it within 48 hours of the loss.",
                          "48 hours")
    assert voice.prose_ok("No. Tyres are not covered under Nil Depreciation.",
                          "No, tyres are not covered by Nil Depreciation.", "no")


def test_jev_cannot_decline_or_reroute_a_computed_figure(store, index, rates):
    question = "Is the figure on claim CL-26-0004802 admissible under the wording?"
    base, base_path = ask(ctx_for(store, index, rates), question)
    assert base["value"] == 35970
    judge = StubJudge({"legal_advice": {"noul": 0.95}, "intent": {"choice": "claim_count",
                                                                   "probabilities": {"claim_count": 0.99}}})
    body, path = ask(ctx_for(store, index, rates, judge=judge), question)
    assert len(judge.calls) == 1 and body == base and path == base_path and body["refused"] is False


# ---------------------------------------------------------------- fix round 2: the model chain sees rule sources only

RECORD_QUESTIONS = ["Tell me about claim CL-26-0004802.", "What did the approval email say about the claim?",
                    "What did the caller say on the helpline about the claim?"]


def prompt_chunks(prompt, index, tag):
    """The chunks named by the passage headers in a rerank listing ("[0] source, locator: ...") or an answer
    prompt ("[P1] source, locator")."""
    by_name = {f"{c.source}, {c.locator}": c for c in index.chunks}
    heads = re.findall(rf"^\[{tag}\d+\] (.+?)(?::\s|$)", prompt, re.M)
    out = []
    for head in heads:
        chunk = by_name.get(head) or next((c for n, c in by_name.items() if head.startswith(n)), None)
        assert chunk is not None, head
        out.append(chunk)
    return out


@pytest.mark.parametrize("question", RECORD_QUESTIONS)
def test_the_model_chain_sees_rule_sources_only_for_staff(store, index, rates, question):
    from test_answer import FakeLLM

    assert any(is_record(c) for c in search(index, question, k=8))  # the old in-force search sent records
    for role, uid in (("claims_executive", "ST-003"), ("claims_manager", "ST-031")):
        llm = FakeLLM(reply=None, rerank="[0]")
        body, path = ask(ctx_for(store, index, rates, llm=llm), question, uid, role)  # no Jev scores
        reranks = [p for s, p in llm.calls if s == answer.RERANK_SYSTEM]
        prompts = llm.answer_prompts()
        assert reranks and prompts
        for chunk in [c for p in reranks for c in prompt_chunks(p, index, "")] \
                + [c for p in prompts for c in prompt_chunks(p, index, "P")]:
            assert not is_record(chunk), chunk.source
            assert chunk.meta.get("status") == "in_force"
        assert not any(name in p for p in reranks + prompts for name in access.INTERNAL_RECORDS)


def test_the_model_chain_gets_the_masked_question(store, index, rates):
    from test_answer import FakeLLM

    llm = FakeLLM(reply=None, rerank="[0]")
    # Strict input validation: "@" is refused before any service (test_inputs.py), so no email reaches one.
    question = ("My mobile is 98765 43210 and Aadhaar 1234 5678 9012. "
                "What can I give LaneSure instead of a lost RC book?")
    ask(ctx_for(store, index, rates, llm=llm), question)
    sent = [p for _, p in llm.calls]
    assert len(sent) >= 2  # the reranker and the answer prompt
    for raw in ("98765 43210", "9876543210", "1234 5678 9012", "123456789012"):
        assert not any(raw in p for p in sent), raw
    assert all("3210" in p and "9012" in p for p in sent)


def test_prose_check_counts_negations():
    import voice

    assert voice.prose_ok("No. Glass is not covered.", "Glass is covered, no exclusions apply.", "no") is False
    assert voice.prose_ok("No. Glass is not covered.", "Glass is not covered under this add-on.", "no") is False
    assert voice.prose_ok("No. Glass is not covered.", "No, glass is not covered.", "no") is True


@pytest.mark.parametrize("value", [None, True, "Schedule A", "not_found", "48 hours"])
def test_negation_count_applies_to_every_value(value):
    import voice

    original = "No. Glass is not covered under Schedule A within 48 hours."
    assert voice.prose_ok(original, "Glass is covered under Schedule A within 48 hours, no exclusions apply.",
                          value) is False
    assert voice.prose_ok(original, "Glass is covered under Schedule A within 48 hours.", value) is False
    assert voice.prose_ok(original, "No, glass is not covered under Schedule A within 48 hours.", value) is True


def test_a_free_text_model_answer_cannot_flip_its_negation():
    import voice

    assert voice.prose_ok("No. X is not covered.", "X is covered, no exclusions apply.", None) is False
