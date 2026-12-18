"""Shared fixtures and helpers. Target modules are imported inside each fixture or helper,
because later tasks create them and a top-level import would break test collection now."""
import json
import sys
from pathlib import Path

import pytest

KIT = Path(__file__).resolve().parent.parent
APP = KIT / "app"
sys.path.insert(0, str(APP))  # the app modules import each other as top-level modules, as app/app.py runs


def load_all_text_chunks():
    """Every chunk in app/cache/chunks.json, as Chunk objects."""
    from ingest import Chunk

    data = json.loads((APP / "cache" / "chunks.json").read_text(encoding="utf-8"))
    return [Chunk(**c) for c in data]


def load_eval_questions():
    """Our own evaluation questions, one JSON object per line of eval/questions.jsonl."""
    lines = (KIT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


@pytest.fixture(autouse=True, scope="session")
def no_real_env(tmp_path_factory):
    """No test reads the real app/.env, and no test reaches a real model or service: config.ENV_FILE points at an
    empty temp folder, and LLM_CHAIN, LLM_MOCK, OPENROUTER_API_KEY, VISION_MODEL, LETTER_HASH_KEY,
    GROQ_API_KEY and WHISPER_MODEL are cleared for the whole session. Session scope, so it is in place
    before the session-scoped store and client fixtures are built."""
    import config

    mp = pytest.MonkeyPatch()
    mp.setattr(config, "ENV_FILE", tmp_path_factory.mktemp("env") / ".env")
    mp.delenv("LLM_CHAIN", raising=False)
    mp.delenv("LLM_MOCK", raising=False)
    mp.delenv("OPENROUTER_API_KEY", raising=False)
    mp.delenv("VISION_MODEL", raising=False)
    mp.delenv("LETTER_HASH_KEY", raising=False)
    mp.delenv("GROQ_API_KEY", raising=False)
    mp.delenv("WHISPER_MODEL", raising=False)
    # M7: Jev and Pinecone are required, so the service does not start without their keys. Tests get placeholder
    # keys and services that never reach the network: Jev fails like an unreachable API (answers fall back as when
    # the API is down), and the Pinecone client cannot be built (retrieval stays BM25). Sarvam is unset (browser voice,
    # no rewrite). A test that needs a service stubs it itself.
    import types

    import jev

    def no_network(*args, **kwargs):
        raise ConnectionError("no network in tests")
    mp.setenv("TYPESAFE_API_KEY", "test-placeholder")
    mp.setenv("PINECONE_API_KEY", "test-placeholder")
    for name in ("SARVAM_API_KEY", "SARVAM_PROSE", "TYPESAFE_API_URL", "SARVAM_LLM_URL"):
        mp.delenv(name, raising=False)
    mp.setattr(jev, "_post", no_network)

    def no_keepalive(*args, **kwargs):  # no thread outlives the stubs; the real one is tested on its own
        return None
    no_keepalive.real = jev.start_keepalive
    mp.setattr(jev, "start_keepalive", no_keepalive)
    mp.setitem(sys.modules, "pinecone", types.SimpleNamespace(Pinecone=no_network, SchemaBuilder=None))
    yield
    mp.undo()


@pytest.fixture(scope="session")
def store():
    import config
    from store import Store

    s = Store(config.load().data_dir / "database" / "lanesure_claims.db")
    yield s
    s.close()


@pytest.fixture(scope="session")
def rates():
    import config
    from calc import load_rates

    return load_rates(config.load().data_dir / "documents" / "06_Rate_Tables.xlsx")


@pytest.fixture(scope="session")
def letters():
    return [c for c in load_all_text_chunks() if "Authorisation" in c.source]


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    import app

    with TestClient(app.app) as c:  # "with" runs the app's startup and shutdown
        yield c
