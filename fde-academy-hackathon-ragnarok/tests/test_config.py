import config


def test_llm_chain_parses_three_fields(monkeypatch):
    monkeypatch.setenv("LLM_CHAIN", "https://a/v1|m1|GROQ_API_KEY,https://b/v1|m2|OPENROUTER_API_KEY")
    s = config.load()
    assert s.llm_chain == [("https://a/v1", "m1", "GROQ_API_KEY"), ("https://b/v1", "m2", "OPENROUTER_API_KEY")]


def test_data_dir_defaults_to_kit_data(monkeypatch):
    monkeypatch.delenv("DATA_DIR", raising=False)
    assert config.load().data_dir.name == "data"
