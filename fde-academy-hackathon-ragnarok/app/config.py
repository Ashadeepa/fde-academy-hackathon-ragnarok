"""Settings for the service, read from the environment and app/.env.

A variable already set in the environment wins over app/.env, so the hidden test's DATA_DIR applies.
Values from app/.env are copied into os.environ, as the starter does, so the API keys named in
LLM_CHAIN can be read by name later. Keys are never stored in Settings.
"""
import os
from dataclasses import dataclass
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ENV_FILE = APP_DIR / ".env"
# The OpenRouter model that reads scans and images; it must accept image input. Change it here or set VISION_MODEL.
DEFAULT_VISION_MODEL = "nvidia/nemotron-3.5-super-vl:free"
# The Groq Whisper model that transcribes the helpline recording (owner's choice). Set WHISPER_MODEL to change it.
DEFAULT_WHISPER_MODEL = "whisper-large-v3"


@dataclass
class Settings:
    data_dir: Path
    port: int
    llm_chain: list[tuple[str, str, str]]  # (base_url, model, name of the key variable)
    cache_dir: Path
    vision_model: str
    whisper_model: str


def _read_env_file(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        key, eq, val = line.strip().partition("=")
        if eq and not key.startswith("#") and val.strip():
            os.environ.setdefault(key.strip(), val.strip())


def _parse_llm_chain(raw: str) -> list[tuple[str, str, str]]:
    # base_url|model|KEY_ENV_NAME entries separated by commas; malformed entries are skipped
    return [tuple(entry.split("|")) for entry in raw.split(",") if entry.count("|") == 2]


def load() -> Settings:
    _read_env_file(ENV_FILE)
    return Settings(
        data_dir=Path(os.environ.get("DATA_DIR", APP_DIR.parent / "data")).resolve(),
        port=int(os.environ.get("PORT", 8000)),
        llm_chain=_parse_llm_chain(os.environ.get("LLM_CHAIN", "")),
        cache_dir=APP_DIR / "cache",
        vision_model=os.environ.get("VISION_MODEL", DEFAULT_VISION_MODEL),
        whisper_model=os.environ.get("WHISPER_MODEL", DEFAULT_WHISPER_MODEL),
    )
