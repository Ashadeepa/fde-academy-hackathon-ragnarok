"""Settings for the service, read from the environment and app/.env.

A variable already set in the environment wins over app/.env, so the hidden test's DATA_DIR applies.
Values from app/.env are copied into os.environ, as the starter does, so the API keys named in
LLM_CHAIN can be read by name later. Keys are never stored in Settings.
"""
import os
from dataclasses import dataclass
from datetime import date
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
ENV_FILE = APP_DIR / ".env"
# The OpenRouter model that reads scans and images; it must accept image input. Change it here or set VISION_MODEL.
DEFAULT_VISION_MODEL = "nvidia/nemotron-3.5-super-vl:free"
# The Groq Whisper model that transcribes the helpline recording (owner's choice). Set WHISPER_MODEL to change it.
DEFAULT_WHISPER_MODEL = "whisper-large-v3"
# "Today" in the scenario (owner ruling 10): the date the rules answer "today" and "now" questions for.
# Set SCENARIO_DATE (YYYY-MM-DD) to change it.
DEFAULT_SCENARIO_DATE = "2026-12-19"
# The services the architecture needs (owner ruling, M7): TypeSafe Jev and Pinecone. The service does not start
# without them. SARVAM_API_KEY is read too, but only model-answer prose and server-side voice need it; without it
# the UI uses the browser's own speech. Keys are read by name from the environment and never stored or printed.
REQUIRED_KEYS = ("TYPESAFE_API_KEY", "PINECONE_API_KEY")
SERVICE_KEYS = REQUIRED_KEYS + ("SARVAM_API_KEY",)


@dataclass
class Settings:
    data_dir: Path
    port: int
    llm_chain: list[tuple[str, str, str]]  # (base_url, model, name of the key variable)
    cache_dir: Path
    vision_model: str
    whisper_model: str
    scenario_date: str  # ISO date


def scenario_date() -> str:
    """The scenario's "today" as an ISO date: SCENARIO_DATE when set, else 2026-12-19. A value that is not a
    YYYY-MM-DD date raises ValueError, so a typo never moves "today" silently."""
    raw = os.environ.get("SCENARIO_DATE", "").strip() or DEFAULT_SCENARIO_DATE
    return date.fromisoformat(raw).isoformat()


def require_service_keys() -> None:
    """Raise RuntimeError, naming the missing variables (never a value), when a required key is empty."""
    missing = [name for name in REQUIRED_KEYS if not os.environ.get(name, "").strip()]
    if missing:
        raise RuntimeError(f"{', '.join(missing)} must be set in app/.env (see app/.env.example); "
                           "the assistant does not start without Jev and Pinecone")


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
        scenario_date=scenario_date(),
    )
