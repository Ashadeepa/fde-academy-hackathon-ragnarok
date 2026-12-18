import time
from types import SimpleNamespace

import llm


class FakeOpenAI:
    """Records each client made; a base URL containing "down" fails like an unreachable provider."""
    made = []

    def __init__(self, base_url, api_key, timeout, max_retries):
        self.base_url, self.api_key, self.timeout, self.max_retries = base_url, api_key, timeout, max_retries
        FakeOpenAI.made.append(self)
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

    def _create(self, model, messages, max_tokens):
        if "down" in self.base_url:
            raise ConnectionError("unreachable")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=f"reply from {model}"))])


def _patch(monkeypatch):
    FakeOpenAI.made = []
    monkeypatch.setattr(llm, "OpenAI", FakeOpenAI)


def test_model_without_a_key_is_skipped_and_none_is_returned(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.delenv("NO_SUCH_KEY", raising=False)
    assert llm.Chain([("https://a/v1", "m1", "NO_SUCH_KEY")])("hello") is None
    assert FakeOpenAI.made == []


def test_chain_falls_through_to_the_next_model(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setenv("KEY_A", "a")
    monkeypatch.setenv("KEY_B", "b")
    chain = llm.Chain([("https://down/v1", "m1", "KEY_A"), ("https://up/v1", "m2", "KEY_B")])
    assert chain("hello", system="rules") == "reply from m2"
    assert [c.max_retries for c in FakeOpenAI.made] == [0, 0]


def test_key_named_none_needs_no_key(monkeypatch):
    _patch(monkeypatch)
    assert llm.Chain([("http://localhost:11434/v1", "local", "NONE")])("hello") == "reply from local"


def test_every_model_failing_returns_none(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setenv("KEY_A", "a")
    assert llm.Chain([("https://down/v1", "m1", "KEY_A")])("hello") is None


def test_passed_deadline_makes_no_call(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setenv("KEY_A", "a")
    assert llm.Chain([("https://up/v1", "m1", "KEY_A")])("hello", deadline=time.monotonic() - 1) is None
    assert FakeOpenAI.made == []


def test_timeout_never_exceeds_the_time_left(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setenv("KEY_A", "a")
    llm.Chain([("https://up/v1", "m1", "KEY_A")])("hello", deadline=time.monotonic() + 5)
    assert FakeOpenAI.made[0].timeout <= 5


def test_mock_mode_returns_the_context_without_a_call(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setenv("LLM_MOCK", "1")
    monkeypatch.setenv("KEY_A", "a")
    assert llm.Chain([("https://up/v1", "m1", "KEY_A")])("QUESTION: q\nCONTEXT:\nthe passages") == "the passages"
    assert FakeOpenAI.made == []


def test_chain_records_the_model_that_answered(monkeypatch):
    _patch(monkeypatch)
    monkeypatch.setenv("KEY_A", "a")
    chain = llm.Chain([("https://up/v1", "router/free", "KEY_A")])
    chain("hello")
    assert chain.answered_by == "router/free (requested)"  # the fake reply names no model

    class Named(FakeOpenAI):
        def _create(self, model, messages, max_tokens):
            out = super()._create(model, messages, max_tokens)
            out.model = "vendor/real-model"
            return out

    monkeypatch.setattr(llm, "OpenAI", Named)
    chain("hello")
    assert chain.answered_by == "vendor/real-model"
