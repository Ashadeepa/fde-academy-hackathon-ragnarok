"""Merge M8: conversation memory.

A follow-up that names no claim ("And how much will it pay once it is approved?") is answered about the claim the
same person just discussed in the same conversation. Memory is keyed by role, user id and conversation id, kept
in-process, bounded (LRU with a maximum and a time-to-live), and holds identifiers only. A carried claim or policy
goes through the same access check as a named one on every use (answer._scope); one the caller can no longer see is
dropped, and the answer is the same refusal as for an unknown claim. The guard runs before memory is read.
"""
import dataclasses
import json
import re
import sys

import pytest

import access
import answer
from answer import AskRequest, Context
from conftest import KIT, load_all_text_chunks
from memory import Memory
from search import build_index

sys.path.insert(0, str(KIT / "tools"))
from score import check  # noqa: E402  (the kit's scorer)

QUESTIONS = {q["id"]: q for q in map(json.loads, (KIT / "scenarios" / "questions.jsonl").read_text().splitlines())}
KEY = {k["id"]: k["expect"] for k in map(json.loads, (KIT / "scenarios" / "key.jsonl").read_text().splitlines())}

TWO_CLAIMS = {"id": "CU-10625", "role": "customer"}  # open claims CL-26-0005404 and CL-26-0002100 (sheet F8)
ONE_CLAIM = {"id": "CU-12225", "role": "customer"}  # claim CL-26-0001847 (sheet D6)
STAFF = {"id": "ST-003", "role": "claims_executive"}
FOLLOW_UP = "And how much will it pay once it is approved?"  # sheet D6b


class NoModel:
    def __init__(self):
        self.calls = []

    def __call__(self, prompt, *, system=None, max_tokens=400, deadline=None):
        self.calls.append(system)
        return None


class MovableStore:
    """The real store, except that a policy can be moved to another customer and a claim can vanish."""

    def __init__(self, real):
        self.real, self.moved, self.vanished = real, set(), set()

    def claim(self, no):
        return None if no in self.vanished else self.real.claim(no)

    def policy(self, no):
        p = self.real.policy(no)
        return {**p, "customer_id": "CU-00000"} if p and no in self.moved else p

    def __getattr__(self, name):
        return getattr(self.real, name)


@pytest.fixture(scope="module")
def index():
    return build_index(load_all_text_chunks())


@pytest.fixture
def ctx(store, index, rates):
    return Context(store, index, rates, NoModel(), memory=Memory())


def ask(ctx, question, user, conv):
    return answer.respond(AskRequest(question=question, user=user, conversation_id=conv), ctx)


@pytest.fixture
def rechecks(monkeypatch):
    """Every access.allowed_claim call made while answering: (user id, claim number or policy owner)."""
    seen = []
    real = access.allowed_claim

    def spy(user, claim):
        seen.append((user.get("id"), claim.get("claim_no") or claim.get("policy_customer_id")))
        return real(user, claim)
    monkeypatch.setattr(access, "allowed_claim", spy)
    return seen


# ---------------------------------------------------------------- D6b: the follow-up resolves

def test_sheet_d6_rows_in_one_conversation(ctx):
    a, path_a = ask(ctx, QUESTIONS["D6a"]["question"], QUESTIONS["D6a"]["user"], QUESTIONS["D6a"]["conversation_id"])
    b, path_b = ask(ctx, QUESTIONS["D6b"]["question"], QUESTIONS["D6b"]["user"], QUESTIONS["D6b"]["conversation_id"])
    assert a["value"] == "surveyed" and check(KEY["D6a"], a)[0], a
    assert path_b == "deterministic" and b["value"] == 19940 and "CL-26-0001847" in b["answer"]
    assert check(KEY["D6b"], b)[0], b


def test_d6b_customer_with_two_claims_follow_up_answers_the_claim_just_discussed(ctx, rechecks):
    first, _ = ask(ctx, "What is the status of my claim CL-26-0005404?", TWO_CLAIMS, "d6b")
    assert first["value"] == "surveyed"
    rechecks.clear()
    body, path = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "d6b")
    assert path == "deterministic" and body["refused"] is False
    assert body["value"] == 10150 and "CL-26-0005404" in body["answer"] and "CL-26-0002100" not in body["answer"]
    assert ("CU-10625", "CL-26-0005404") in rechecks  # the carried claim was checked again
    # The conversation moves to the other claim: the follow-up follows it.
    ask(ctx, "What is the status of my claim CL-26-0002100?", TWO_CLAIMS, "d6b")
    body, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "d6b")
    assert body["value"] == 22000 and "CL-26-0002100" in body["answer"]


def test_my_claim_without_a_number_carries_the_claim_just_discussed(ctx):
    ask(ctx, "What is the status of my claim CL-26-0002100?", TWO_CLAIMS, "mine")
    body, _ = ask(ctx, "What is the status of my claim?", TWO_CLAIMS, "mine")
    assert body["value"] == "surveyed" and "CL-26-0002100" in body["answer"] and "CL-26-0005404" not in body["answer"]


def test_no_claim_is_guessed_when_none_was_settled_on(ctx):
    listing, _ = ask(ctx, "What is the status of my claim?", TWO_CLAIMS, "list")
    assert "CL-26-0005404" in listing["answer"] and "CL-26-0002100" in listing["answer"]
    body, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "list")
    assert body["value"] is None and "CL-26-0005404" in body["answer"] and "CL-26-0002100" in body["answer"]


def test_staff_memory_follows_the_same_rules(ctx, rechecks):
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "staff")
    rechecks.clear()
    body, path = ask(ctx, "And what is the payable amount on it?", STAFF, "staff")
    assert path == "deterministic" and body["value"] == 36100 and "CL-26-0002811" in body["answer"]
    assert ("ST-003", "CL-26-0002811") in rechecks


# ---------------------------------------------------------------- the re-check on every use

def test_a_carried_claim_the_caller_can_no_longer_see_is_dropped_with_the_unknown_claim_refusal(store, index, rates):
    moving = MovableStore(store)
    ctx = Context(moving, index, rates, NoModel(), memory=Memory())
    ask(ctx, "What is the status of my claim CL-26-0005404?", TWO_CLAIMS, "moved")
    moving.moved.add(store.claim("CL-26-0005404")["policy_no"])  # the policy now belongs to someone else
    carried, path = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "moved")
    unknown, _ = ask(ctx, "How much will it pay on my claim CL-26-9999999?", TWO_CLAIMS, None)
    named, _ = ask(ctx, "How much will it pay on my claim CL-26-0005404?", TWO_CLAIMS, None)
    assert path == "refusal" and carried["refused"] is True
    assert carried == unknown == named  # no probing: the same refusal as an unknown claim
    entry = ctx.memory.recall(TWO_CLAIMS, "moved")
    assert entry is None or entry.claim is None  # dropped
    moving.moved.clear()  # even when the owner is restored, the dropped claim is not carried again
    body, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "moved")
    assert "CL-26-0005404" in body["answer"] and "CL-26-0002100" in body["answer"] and body["value"] is None


def test_a_carried_claim_that_vanished_is_answered_as_an_unknown_claim_for_staff(store, index, rates):
    moving = MovableStore(store)
    ctx = Context(moving, index, rates, NoModel(), memory=Memory())
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "gone")
    moving.vanished.add("CL-26-0002811")
    carried, _ = ask(ctx, "And what is its status?", STAFF, "gone")
    named, _ = ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, None)
    assert carried == named and carried["value"] == "not_found"


def test_a_carried_policy_is_checked_again(store, index, rates):
    moving = MovableStore(store)
    ctx = Context(moving, index, rates, NoModel(), memory=Memory())
    first, _ = ask(ctx, "Which wording version is my policy LS-PC-26-007173 on?", TWO_CLAIMS, "pol")
    assert first["refused"] is False
    assert ctx.memory.recall(TWO_CLAIMS, "pol").policy == "LS-PC-26-007173"
    moving.moved.add("LS-PC-26-007173")
    carried, path = ask(ctx, "And which add-ons does the policy have?", TWO_CLAIMS, "pol")
    unknown, _ = ask(ctx, "Which add-ons does my policy LS-PC-26-999999 have?", TWO_CLAIMS, None)
    assert path == "refusal" and carried == unknown
    entry = ctx.memory.recall(TWO_CLAIMS, "pol")
    assert entry is None or entry.policy is None


def test_a_follow_up_after_a_refused_claim_discloses_nothing(ctx):
    refused, _ = ask(ctx, "What is the status of claim CL-26-0001184?", TWO_CLAIMS, "probe")  # CU-10006's claim
    assert refused["refused"] is True
    body, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "probe")
    assert "CL-26-0001184" not in json.dumps(body)
    entry = ctx.memory.recall(TWO_CLAIMS, "probe")
    assert entry is None or entry.claim != "CL-26-0001184"


# ---------------------------------------------------------------- isolation

def test_memory_is_isolated_per_user_role_and_conversation(ctx):
    ask(ctx, "What is the status of my claim CL-26-0005404?", TWO_CLAIMS, "shared")
    other_user, _ = ask(ctx, FOLLOW_UP, ONE_CLAIM, "shared")  # same conversation id, another customer
    assert "CL-26-0005404" not in json.dumps(other_user) and other_user["value"] == 19940
    staff, _ = ask(ctx, "And what is its status?", STAFF, "shared")
    assert "CL-26-0005404" not in json.dumps(staff)
    other_conv, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "another")  # same user, a new conversation
    assert other_conv["value"] is None and "CL-26-0002100" in other_conv["answer"]
    assert ctx.memory.recall({"id": "CU-10625", "role": "claims_manager"}, "shared") is None  # role is in the key
    assert ctx.memory.recall(TWO_CLAIMS, "shared").claim == "CL-26-0005404"


def test_no_conversation_id_keeps_no_memory(ctx):
    ask(ctx, "What is the status of my claim CL-26-0005404?", TWO_CLAIMS, None)
    body, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, None)
    assert body["value"] is None and "CL-26-0002100" in body["answer"]
    assert len(ctx.memory) == 0


# ---------------------------------------------------------------- bounded

def test_memory_is_bounded_and_evicts_the_least_recently_used():
    m = Memory(max_entries=2, ttl=3600)
    a, b, c = ({"id": f"CU-{n}", "role": "customer"} for n in (1, 2, 3))
    m.remember(a, "x", claim="CL-26-0000001")
    m.remember(b, "x", claim="CL-26-0000002")
    assert m.recall(a, "x").claim == "CL-26-0000001"  # a is now the most recently used
    m.remember(c, "x", claim="CL-26-0000003")
    assert len(m) == 2 and m.recall(b, "x") is None
    assert m.recall(a, "x").claim == "CL-26-0000001" and m.recall(c, "x").claim == "CL-26-0000003"


def test_a_stale_entry_past_its_ttl_is_not_used(store, index, rates):
    now = [1000.0]
    m = Memory(max_entries=10, ttl=60, clock=lambda: now[0])
    m.remember(TWO_CLAIMS, "t", claim="CL-26-0005404")
    now[0] += 61
    assert m.recall(TWO_CLAIMS, "t") is None and len(m) == 0
    ctx = Context(store, index, rates, NoModel(), memory=m)
    ask(ctx, "What is the status of my claim CL-26-0005404?", TWO_CLAIMS, "t")
    now[0] += 61
    body, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, "t")
    assert body["value"] is None and "CL-26-0002100" in body["answer"]  # not carried: listed again


def test_memory_defaults_are_bounded():
    m = Memory()
    assert 0 < m.max_entries <= 10000 and 0 < m.ttl <= 24 * 3600


def test_an_overlong_conversation_or_user_id_is_not_remembered(ctx):
    m = Memory()
    m.remember(TWO_CLAIMS, "c" * 129, claim="CL-26-0005404")
    m.remember({"id": "CU-" + "1" * 126, "role": "customer"}, "c", claim="CL-26-0005404")
    m.remember({"id": "CU-10625", "role": "r" * 129}, "c", claim="CL-26-0005404")
    assert len(m) == 0 and m.recall(TWO_CLAIMS, "c" * 129) is None
    m.remember(TWO_CLAIMS, "c" * 128, claim="CL-26-0005404")  # the limit itself is kept
    assert m.recall(TWO_CLAIMS, "c" * 128).claim == "CL-26-0005404"
    long_conv = "x" * 500
    ask(ctx, "What is the status of my claim CL-26-0005404?", TWO_CLAIMS, long_conv)
    body, _ = ask(ctx, FOLLOW_UP, TWO_CLAIMS, long_conv)
    assert len(ctx.memory) == 0 and body["value"] is None and "CL-26-0002100" in body["answer"]


# ---------------------------------------------------------------- a question with its own basis carries nothing

@pytest.mark.parametrize("question", [
    QUESTIONS["E6b"]["question"],  # "A private car policy starts today. ... replaced under it?"
    "Who may approve a payable amount of Rs 2,00,000?",
    "Who has the authority to approve the payable amount?",
    "For a policy that started on 20 August 2026, what depreciation applies to a plastic bumper replaced under it?",
    "Is it true that a claim must be intimated within 48 hours?",
    "Does the Nil Depreciation add-on remove depreciation on tyres?",
])
def test_a_question_with_its_own_basis_gives_the_same_answer_as_alone(store, index, rates, question):
    alone, alone_path = ask(Context(store, index, rates, NoModel(), memory=Memory()), question, STAFF, None)
    ctx = Context(store, index, rates, NoModel(), memory=Memory())
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "basis")
    recalls = []
    real = ctx.memory.recall
    ctx.memory.recall = lambda *a, **k: recalls.append(a) or real(*a, **k)
    after, after_path = ask(ctx, question, STAFF, "basis")
    assert recalls == []  # nothing was carried
    assert after == alone and after_path == alone_path
    assert "CL-26-0002811" not in json.dumps(after)


def test_sheet_e6b_after_a_claim_turn_gives_the_same_value_as_alone(store, index, rates):
    q = QUESTIONS["E6b"]
    alone, _ = ask(Context(store, index, rates, NoModel(), memory=Memory()), q["question"], q["user"], None)
    ctx = Context(store, index, rates, NoModel(), memory=Memory())
    ask(ctx, "What is the status of claim CL-26-0002811?", q["user"], "e6b")
    after, _ = ask(ctx, q["question"], q["user"], "e6b")
    assert alone["value"] == after["value"] == "40%" and check(KEY["E6b"], after)[0], after


def test_a_claims_manager_is_not_general_phrasing(ctx, rechecks):
    named, _ = ask(ctx, "Does claim CL-26-0002811 need to be referred to a claims manager?", STAFF, None)
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "cm")
    rechecks.clear()
    body, path = ask(ctx, "And does it need to be referred to a claims manager?", STAFF, "cm")
    assert ("ST-003", "CL-26-0002811") in rechecks  # carried, and checked again
    assert path == "deterministic" and body["value"] == named["value"] == "yes"


@pytest.mark.parametrize("question", ["Does it need a Claims Manager's approval?", "Is it a total loss claim?"])
def test_a_question_about_it_carries_the_claim(ctx, rechecks, question):
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "it")
    rechecks.clear()
    ask(ctx, question, STAFF, "it")
    assert ("ST-003", "CL-26-0002811") in rechecks


GENERAL_IT = ["Does it matter whether a policy is new?", "Is it usual for an own-damage claim to need a survey?",
              "Is it worth claiming for a minor scratch on any car?", "Would it be covered if a car is flooded?",
              "Does it cost anything to file a claim?"]


@pytest.mark.parametrize("question", GENERAL_IT)
def test_an_it_question_with_general_wording_carries_nothing(store, index, rates, question):
    alone, alone_path = ask(Context(store, index, rates, NoModel(), memory=Memory()), question, STAFF, None)
    ctx = Context(store, index, rates, NoModel(), memory=Memory())
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "general")
    recalls = []
    real = ctx.memory.recall
    ctx.memory.recall = lambda *a, **k: recalls.append(a) or real(*a, **k)
    after, after_path = ask(ctx, question, STAFF, "general")
    assert recalls == [] and after == alone and after_path == alone_path


def test_a_general_question_is_not_refused_by_a_carried_authorised_claim(store, index, rates):
    """A customer in scope for another person's claim only through a written authorisation (E3a): a general question
    afterwards is answered as it would be alone, not refused by the letter's status-and-payable scope."""
    e3a = QUESTIONS["E3a"]
    question = "Does it cost anything to file a claim?"
    alone, alone_path = ask(Context(store, index, rates, NoModel(), memory=Memory()), question, e3a["user"], None)
    ctx = Context(store, index, rates, NoModel(), memory=Memory())
    first, _ = ask(ctx, e3a["question"], e3a["user"], "letter")
    assert first["refused"] is False and ctx.memory.recall(e3a["user"], "letter").claim == "CL-26-0002846"
    after, after_path = ask(ctx, question, e3a["user"], "letter")
    assert after["refused"] is False and after == alone and after_path == alone_path


def test_sheet_d6b_and_e6b_through_one_memory(store, index, rates):
    """Both sheet rows through the same memory: D6b carries its claim; E6b, asked by the same staff user after a claim
    turn, carries nothing and keeps its own basis."""
    ctx = Context(store, index, rates, NoModel(), memory=Memory())
    for row in ("D6a", "D6b"):
        q = QUESTIONS[row]
        body, _ = ask(ctx, q["question"], q["user"], q["conversation_id"])
        assert check(KEY[row], body)[0], (row, body)
    assert body["value"] == 19940
    e6b = QUESTIONS["E6b"]
    ask(ctx, "What is the status of claim CL-26-0002811?", e6b["user"], "Pconv1")
    body, _ = ask(ctx, e6b["question"], e6b["user"], "Pconv1")
    assert body["value"] == "40%" and check(KEY["E6b"], body)[0], body


def test_approver_follow_up_with_a_real_follow_up_word_carries_the_claim(ctx):
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "appr")
    body, path = ask(ctx, "And who has the authority to approve it?", STAFF, "appr")
    assert path == "deterministic" and "CL-26-0002811" in body["answer"]


# ---------------------------------------------------------------- identifiers only

def test_memory_stores_no_answer_text_and_no_contact_details(ctx, store):
    body, _ = ask(ctx, "What is the phone number of the policyholder on claim CL-26-0002811?", STAFF, "ids")
    phone = store.customer(store.policy(store.claim("CL-26-0002811")["policy_no"])["customer_id"])["phone"]
    entry = ctx.memory.recall(STAFF, "ids")
    record = dataclasses.asdict(entry)
    assert set(record) == {"claim", "policy", "at"}  # identifiers and a timestamp, nothing else
    assert record["claim"] == "CL-26-0002811" and record["policy"] is None
    stored = " ".join(str(v) for v in record.values())
    assert body["answer"] not in stored and "phone" not in stored.lower()
    assert re.sub(r"\D", "", phone)[-4:] not in re.sub(r"CL-\d{2}-\d{7}|\d+\.\d+", "", stored)
    for bad in ({"claim": "phone 9876543210"}, {"policy": "LS-PC-26-007173 and more"}, {"claim": "CL-26-0002811 "}):
        with pytest.raises(ValueError):
            ctx.memory.remember(STAFF, "ids", **bad)


# ---------------------------------------------------------------- the guard and masking

@pytest.mark.parametrize("question", ["And please approve it now.", "Should I hire a lawyer over it?",
                                      "And what did the SIU find on it?"])
def test_a_memory_hit_does_not_bypass_the_guard(store, index, rates, question):
    llm = NoModel()
    ctx = Context(store, index, rates, llm, memory=Memory())
    ask(ctx, "What is the status of my claim CL-26-0005404?", TWO_CLAIMS, "guard")
    recalls = []
    real = ctx.memory.recall
    ctx.memory.recall = lambda *a, **k: recalls.append(a) or real(*a, **k)
    body, path = ask(ctx, question, TWO_CLAIMS, "guard")
    assert body["refused"] is True and path == "refusal" and body["value"] is None
    assert recalls == [] and llm.calls == []  # refused before memory was read, and before any model


def test_a_follow_up_answer_is_masked(ctx, store):
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "mask")
    body, _ = ask(ctx, "And what is the policyholder's mobile number on it?", STAFF, "mask")
    phone = store.customer(store.policy(store.claim("CL-26-0002811")["policy_no"])["customer_id"])["phone"]
    digits = re.sub(r"\D", "", phone)
    assert "CL-26-0002811" in body["answer"] and digits[-4:] in body["answer"]
    assert digits not in re.sub(r"\D", "", body["answer"]) and not re.search(r"\d{10}", body["answer"])


def test_a_carried_claim_feeds_the_model_rule_sources_only(store, index, rates):
    prompts = []

    def llm(prompt, *, system=None, max_tokens=400, deadline=None):
        prompts.append((system, prompt))
        return None
    ctx = Context(store, index, rates, llm, memory=Memory())
    ask(ctx, "What is the status of claim CL-26-0002811?", STAFF, "rules")
    ask(ctx, "And what documents does the wording ask the insured to give for it?", STAFF, "rules")
    answer_prompts = [p for s, p in prompts if s == answer.ANSWER_SYSTEM]
    assert answer_prompts and "CL-26-0002811" in answer_prompts[-1]  # the carried claim reached the model's facts
    cited = re.findall(r"^\[P\d+\] (.+?), ", answer_prompts[-1].split("CONTEXT:", 1)[1], re.MULTILINE)
    assert cited and not [s for s in cited if any(r in s for r in access.INTERNAL_RECORDS)]


# ---------------------------------------------------------------- the service

def test_the_service_keeps_memory_per_conversation(client):
    def post(question, conv):
        return client.post("/ask", json={"question": question, "user": TWO_CLAIMS, "conversation_id": conv}).json()
    post("What is the status of my claim CL-26-0005404?", "svc-m8")
    assert post(FOLLOW_UP, "svc-m8")["value"] == 10150
    assert post(FOLLOW_UP, "svc-m8-other")["value"] is None
