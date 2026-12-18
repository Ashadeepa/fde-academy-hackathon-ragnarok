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


@pytest.fixture(scope="session")
def store():
    import config
    from store import Store

    return Store(config.load().data_dir / "database" / "lanesure_claims.db")


@pytest.fixture(scope="session")
def rates():
    import config
    from calc import load_rates

    return load_rates(config.load().data_dir / "documents" / "06_Rate_Tables.xlsx")


@pytest.fixture(scope="session")
def letters():
    return [c for c in load_all_text_chunks() if "18_Customer_Letters" in c.source]


@pytest.fixture(scope="session")
def client():
    from fastapi.testclient import TestClient

    import app

    return TestClient(app.app)
