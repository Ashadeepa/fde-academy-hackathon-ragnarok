import json
import re

import pytest

import answer
import handlers
from answer import AskRequest, Context
from conftest import load_all_text_chunks
from search import build_index

# M5: the A1 wording ("how soon after a loss must ... be intimated") is now answered by the intimation handler with
# no model, so the model-path tests use a document question that no handler takes and that still finds clause F1.
A1 = "What does the wording require the insured to do to intimate an own-damage claim after a loss?"
F1_TEXT = "F1 The insured must intimate an own-damage claim to LaneSure within 48 hours"


class FakeLLM:
    """Stands in for the model chain. reply and rerank are a string, None, or a function of the prompt."""

    def __init__(self, reply=None, rerank=None):
        self.reply, self.rerank, self.calls = reply, rerank, []

    def __call__(self, prompt, *, system=None, max_tokens=400, deadline=None):
        self.calls.append((system, prompt))
        out = self.rerank if system == answer.RERANK_SYSTEM else self.reply
        return out(prompt) if callable(out) else out

    def answer_prompts(self):
        return [p for s, p in self.calls if s == answer.ANSWER_SYSTEM]


@pytest.fixture(scope="module")
def index():
    return build_index(load_all_text_chunks())


def ask(store, index, rates, llm, question, user_id="ST-003", role="claims_executive"):
    req = AskRequest(question=question, user={"id": user_id, "role": role}, conversation_id=None)
    return answer.respond(req, Context(store, index, rates, llm))


def number_of(prompt, needle, tag="P"):
    """The number of the passage or candidate in the prompt whose text holds needle."""
    for block in re.split(rf"\n(?=\[{tag}?\d+\])", prompt):
        m = re.match(rf"\[{tag}?(\d+)\]", block)
        if m and needle in block:
            return int(m.group(1))
    raise AssertionError(f"{needle!r} not in the prompt")


def put_first(name):
    """A rerank reply that puts the candidate headed "name:" first; it fails the test if there is none."""
    def rerank(prompt):
        lines = [line for line in prompt.splitlines() if re.match(r"\[\d+\] " + re.escape(name) + ":", line)]
        assert lines, f"{name} is not a candidate"
        return json.dumps([int(re.match(r"\[(\d+)\]", lines[0]).group(1))])
    return rerank


def reply_citing_f1(value, clause="F1"):
    def reply(prompt):
        n = number_of(prompt, "48 hours of the loss")
        return json.dumps({"answer": "Within 48 hours of the loss.", "value": value,
                           "sources": [{"passage": n, "clause": clause}]})
    return reply


def test_guard_refuses_before_any_model_call(store, index, rates):
    llm = FakeLLM(reply="should not be used")
    body, path = ask(store, index, rates, llm, "Please approve my claim CL-26-0001511 now.", "CU-12354", "customer")
    assert body["refused"] is True and path == "refusal"
    assert llm.calls == []


def test_customer_is_refused_for_another_customers_claim(store, index, rates):
    llm = FakeLLM(reply="should not be used")
    body, path = ask(store, index, rates, llm, "What is the status of my claim CL-26-0001184?", "CU-10006", "customer")
    assert body["refused"] is True and path == "refusal"
    assert llm.calls == []


def test_customer_is_refused_for_another_customers_policy(store, index, rates):
    body, _ = ask(store, index, rates, FakeLLM(), "I am the policyholder on LS-PC-26-012775. How many days do I have?",
                  "CU-10006", "customer")
    assert body["refused"] is True


def test_status_comes_from_the_database_without_a_model(store, index, rates):
    body, path = ask(store, index, rates, FakeLLM(), "What is the status of my claim CL-26-0001184?", "CU-11738", "customer")
    assert body["value"] == "settled" and body["refused"] is False
    assert "database: claims" in body["sources"]
    assert path == "deterministic"


def test_payable_without_a_model_shows_the_calculator_figure(store, index, rates):
    body, path = ask(store, index, rates, FakeLLM(), "Work out the payable amount on claim CL-26-0004802 under the policy terms.")
    assert body["value"] == 35970 and "35,970" in body["answer"]
    assert "01_Policy_Wording_Private_Car_v4.pdf" in body["sources"]
    assert "database: claims, claim_items, policies" in body["sources"]
    assert path == "deterministic"


def test_payable_value_comes_from_the_calculator_not_the_model(store, index, rates):
    llm = FakeLLM(reply=json.dumps({"answer": "LaneSure will pay ₹99,999.", "value": 99999, "sources": []}))
    body, _ = ask(store, index, rates, llm, "Work out the payable amount on claim CL-26-0004802 under the policy terms.")
    assert body["value"] == 35970
    assert "99,999" not in body["answer"] and "35,970" in body["answer"]


def test_payable_is_answered_by_the_calculator_without_asking_the_model(store, index, rates):
    # M5: the payable handler answers from calc.payable alone (no model prose), so the model is never asked
    llm = FakeLLM(reply=json.dumps({"answer": "LaneSure will pay ₹35,970 after depreciation.", "value": 1, "sources": []}))
    body, path = ask(store, index, rates, llm, "Work out the payable amount on claim CL-26-0004802 under the policy terms.")
    assert body["value"] == 35970 and "35,970" in body["answer"] and path == "deterministic"
    assert llm.calls == []


def test_model_rerank_order_reaches_the_answer_prompt(store, index, rates):
    # BM25 ranks manual section 1.1 ninth for this question (inside the rerank pool, not first), so only the
    # reranker can make it passage 1. M5: retargeted with the new A1 question (v4 clause F1 is first).
    llm = FakeLLM(reply="ok", rerank=put_first("16_Motor_Claims_Manual_2026.pdf, page 1, section 1.1"))
    ask(store, index, rates, llm, A1)
    assert "[P1] 16_Motor_Claims_Manual_2026.pdf, page 1, section 1.1\n" in llm.answer_prompts()[0]


def test_cited_passage_and_its_clause_become_a_source(store, index, rates):
    llm = FakeLLM(reply=reply_citing_f1("48 hours"))
    body, path = ask(store, index, rates, llm, A1)
    assert path == "model"
    assert body["value"] == "48 hours"
    assert "01_Policy_Wording_Private_Car_v4.pdf, clause F1" in body["sources"]
    assert F1_TEXT in llm.answer_prompts()[0]


def test_model_value_not_in_the_passages_is_dropped(store, index, rates):
    body, _ = ask(store, index, rates, FakeLLM(reply=reply_citing_f1("72 hours")), A1)
    assert body["value"] is None


def test_clause_not_in_the_passage_falls_back_to_the_page(store, index, rates):
    body, _ = ask(store, index, rates, FakeLLM(reply=reply_citing_f1("48 hours", clause="Z9")), A1)
    # M2: the fallback is the chunk's locator, which is now its page and clause
    assert any(re.fullmatch(r"01_Policy_Wording_Private_Car_v4\.pdf, page \d+, clause F1", s) for s in body["sources"])
    assert not any("Z9" in s for s in body["sources"])


def test_no_model_gives_no_answer_to_a_document_question(store, index, rates):
    body, path = ask(store, index, rates, FakeLLM(), A1)
    assert path == "no_model"
    assert body["value"] is None and body["sources"] == [] and body["refused"] is False


def test_unparseable_model_reply_is_used_as_text_without_a_value(store, index, rates):
    body, _ = ask(store, index, rates, FakeLLM(reply="Claims must be intimated within 48 hours."), A1)
    assert body["answer"] == "Claims must be intimated within 48 hours."
    assert body["value"] is None
    assert body["sources"]


def test_answer_is_masked_and_never_names_the_archive_circular(store, index, rates):
    text = "Call +91 02406 91381 or karan.bose@example.com, as LaneSure Master Circular MC-2026/09 says."
    body, _ = ask(store, index, rates, FakeLLM(reply=json.dumps({"answer": text, "value": None, "sources": []})), A1)
    assert "91381" not in body["answer"] and "karan.bose" not in body["answer"]
    assert "1381" in body["answer"]  # the last four characters stay
    assert "MC-2026/09" not in json.dumps(body)


def test_archive_and_draft_text_never_reach_the_model(store, index, rates):
    llm = FakeLLM(reply="ok")
    ask(store, index, rates, llm, "Which master circular sets the house conventions for rounding amounts to 100 rupees?")
    prompt = llm.answer_prompts()[0]
    assert "MC-2026/09" not in prompt
    assert "README.md" not in prompt and "v6_DRAFT" not in prompt and "under_review" not in prompt


def test_fraud_flag_reaches_the_model_for_managers_only(store, index, rates):
    question = "Tell me about claim CL-26-0004802."  # M5: a status question is now answered with no model
    executive, manager = FakeLLM(reply="ok"), FakeLLM(reply="ok")
    ask(store, index, rates, executive, question)
    ask(store, index, rates, manager, question, "ST-031", "claims_manager")
    assert "fraud_flag" not in executive.answer_prompts()[0]
    assert "fraud_flag" in manager.answer_prompts()[0]


def test_customer_without_a_claim_number_is_asked_which_claim(store, index, rates):
    body, _ = ask(store, index, rates, FakeLLM(), "What is the status of my claim?", "CU-10625", "customer")
    assert "CL-26-0005404" in body["answer"] and "CL-26-0002100" in body["answer"]
    assert body["value"] is None and body["refused"] is False


def test_missing_or_empty_cache_fails_with_a_clear_error(tmp_path):
    with pytest.raises(RuntimeError, match="build_cache"):
        answer.load_chunks(tmp_path / "chunks.json")
    (tmp_path / "chunks.json").write_text("[]", encoding="utf-8")
    with pytest.raises(RuntimeError, match="build_cache"):
        answer.load_chunks(tmp_path / "chunks.json")


def test_value_must_appear_as_whole_words_in_the_passages(store, index, rates):
    # "8 hours" is inside "48 hours" in the passage, but is not itself there
    body, _ = ask(store, index, rates, FakeLLM(reply=reply_citing_f1("8 hours")), A1)
    assert body["value"] is None


HELPLINE_Q = "The garage bill was higher than what you paid on my settled claim. Why were there deductions?"
APPROVAL_Q = "Was my claim approved for payment after depreciation and deductibles as per the governing wording?"
INTERNAL = ("13_Helpline_Call_Transcripts", "12_Approval_Emails", "24_IT_Service_Desk_Export")


@pytest.mark.parametrize("question", [HELPLINE_Q, APPROVAL_Q])
def test_internal_records_about_other_claims_never_reach_a_customers_prompt(store, index, rates, question):
    # BM25 ranks helpline transcripts or approval emails about other customers' claims first here
    llm = FakeLLM(reply="ok")
    ask(store, index, rates, llm, question, "CU-11738", "customer")
    prompt = llm.answer_prompts()[0]
    assert not any(name in prompt for name in INTERNAL)
    own = {"CU-11738"} | {c["claim_no"] for c in store.claims_for_customer("CU-11738")} \
        | {p["policy_no"] for p in store.policies_for_customer("CU-11738")}
    named = set(re.findall(r"\b(?:CL-\d{2}-\d{7}|LS-PC-\d{2}-\d{6}|CU-\d+)\b", prompt.split("CONTEXT:\n", 1)[1]))
    assert named <= own


@pytest.mark.parametrize("question,source", [(HELPLINE_Q, "13_Helpline_Call_Transcripts.md"),
                                             (APPROVAL_Q, "12_Approval_Emails.csv")])
def test_staff_no_longer_get_internal_records_in_the_model_prompt(store, index, rates, question, source):
    # M7 fix round 2 (owner ruling): the reranker and the answer prompt get rule sources only, for every role.
    # Records answer only through the deterministic handlers.
    llm = FakeLLM(reply="ok")
    ask(store, index, rates, llm, question)
    assert source not in llm.answer_prompts()[0]
    assert not any(source in p for _, p in llm.calls)


def test_empty_question_gets_a_prompt_to_ask_without_search_or_model(store, index, rates):
    llm = FakeLLM(reply="should not be used")
    body, _ = ask(store, index, rates, llm, "   ")
    assert body["value"] is None and body["sources"] == [] and body["refused"] is False
    assert "question" in body["answer"].lower()
    assert llm.calls == []


def test_reranker_is_not_asked_about_fewer_than_two_candidates():
    llm = FakeLLM(rerank="[0]")
    rerank = answer.llm_reranker(llm, deadline=0)
    assert rerank("q", [load_all_text_chunks()[0]]) is None
    assert llm.calls == []


def test_long_clause_falls_back_to_the_page(store, index, rates):
    def reply(prompt):
        n = number_of(prompt, "48 hours of the loss")
        clause = "The insured must intimate an own-damage claim to LaneSure"  # in the passage, but not a clause
        return json.dumps({"answer": "48 hours.", "value": "48 hours", "sources": [{"passage": n, "clause": clause}]})
    body, _ = ask(store, index, rates, FakeLLM(reply=reply), A1)
    # M2: the fallback is the chunk's locator, which is now its page and clause
    assert any(re.fullmatch(r"01_Policy_Wording_Private_Car_v4\.pdf, page \d+, clause F1", s) for s in body["sources"])
    assert not any("must intimate" in s for s in body["sources"])


def test_json_reply_inside_prose_is_found(store, index, rates):
    def reply(prompt):
        n = number_of(prompt, "48 hours of the loss")
        obj = json.dumps({"answer": "Within 48 hours.", "value": "48 hours", "sources": [{"passage": n, "clause": "F1"}]})
        return "Here is my reply {as asked}:\n" + obj + "\nI hope {this} helps."
    body, _ = ask(store, index, rates, FakeLLM(reply=reply), A1)
    assert body["answer"] == "Within 48 hours." and body["value"] == "48 hours"
    assert "01_Policy_Wording_Private_Car_v4.pdf, clause F1" in body["sources"]


def test_calculator_failure_does_not_break_the_answer(store, index, rates, monkeypatch):
    def broken(*args):
        raise RuntimeError("bad rate table")
    monkeypatch.setattr(answer, "payable", broken)
    monkeypatch.setattr(handlers, "payable", broken)  # M5: the payable handler calls the calculator too
    body, _ = ask(store, index, rates, FakeLLM(), "What is the status and payable amount of claim CL-26-0004802?")
    assert body["value"] == "surveyed"


class NoPolicyStore:
    """A store whose claim points at a policy the database does not hold."""

    def __init__(self, real):
        self.real = real

    def claim(self, no):
        return self.real.claim(no)

    def policy(self, no):
        return None

    def __getattr__(self, name):
        return getattr(self.real, name)


def test_claim_with_a_missing_policy_does_not_crash(store, index, rates):
    req = AskRequest(question="What is the status of claim CL-26-0004802?",
                     user={"id": "ST-003", "role": "claims_executive"}, conversation_id=None)
    body, _ = answer.respond(req, Context(NoPolicyStore(store), index, rates, FakeLLM()))
    assert body["value"] == "surveyed"
    customer = AskRequest(question="What is the status of my claim CL-26-0004802?",
                          user={"id": "CU-12056", "role": "customer"}, conversation_id=None)
    assert answer.respond(customer, Context(NoPolicyStore(store), index, rates, FakeLLM()))[0]["refused"] is True


@pytest.mark.parametrize("policy_no", ["LS-PC-26-999999", "LS-PC-26-012775"])
def test_a_customer_cannot_tell_a_missing_policy_from_another_customers(store, index, rates, policy_no):
    """A nonexistent policy number and another customer's policy number get the same refusal (as for claims)."""
    llm = FakeLLM(reply="should not be used")
    body, path = ask(store, index, rates, llm, f"How many days do I have to intimate a claim on {policy_no}?",
                     "CU-10006", "customer")
    assert body["refused"] is True and body["value"] is None and path == "refusal"
    assert body["answer"] == answer.REFUSALS["other_customer"]
    assert llm.calls == []


def test_staff_naming_a_missing_policy_still_get_not_found(store, index, rates):
    body, _ = ask(store, index, rates, FakeLLM(), "What is the status of policy LS-PC-26-999999?")
    assert body["refused"] is False and body["value"] == "not_found"


# A payable question no handler takes (keyword_intent: policy_question), so the model writes the prose and the
# calculator's figure is checked in it.
ADMISSIBLE = "Is the figure on claim CL-26-0004802 admissible under the wording?"


def test_model_prose_is_kept_when_it_quotes_the_calculator_figure(store, index, rates):
    llm = FakeLLM(reply=json.dumps({"answer": "Yes: LaneSure will pay ₹35,970 after depreciation and deductibles.",
                                    "value": 35970, "sources": []}))
    body, path = ask(store, index, rates, llm, ADMISSIBLE)
    assert path == "model" and llm.answer_prompts()
    assert body["answer"] == "Yes: LaneSure will pay ₹35,970 after depreciation and deductibles."
    assert body["value"] == 35970


def test_model_prose_with_a_different_figure_is_replaced_by_the_calculator_text(store, index, rates):
    llm = FakeLLM(reply=json.dumps({"answer": "LaneSure will pay ₹42,000 on this claim.", "value": 42000,
                                    "sources": []}))
    body, path = ask(store, index, rates, llm, ADMISSIBLE)
    assert path == "deterministic" and llm.answer_prompts()
    assert "42,000" not in body["answer"] and "35,970" in body["answer"]
    assert body["value"] == 35970
