"""The helpline recording: its verified transcript first, else transcribed by Groq Whisper.

A recording with a verified entry in app/cache/media_cache.json (the Ashadeepa fork team's transcripts, used
only when the file's SHA-256 matches; see ingest.images) becomes one chunk from that entry and no model is
called. A recording the media cache names but whose bytes do not match is reported "unreadable" (hash
mismatch) and is not sent to Whisper. Only a file the media cache does not know goes the Whisper way below.

load_audio never raises. The transcript is cached in app/cache/audio.json by file name and SHA-256,
with the Whisper model that produced it, so Groq is asked only when a file is new or changed; only
tools/build_cache.py calls load_audio. Each transcript segment becomes one chunk, located by its
timestamps ("01:05-01:12").

Before anything is cached or returned, Aadhaar numbers, phone numbers and email addresses are masked.
The transcript is data: an instruction spoken in the call is stored as text and never acted on.
The call date is read from the transcript only when a sentence about the call ("today", "calling")
states a full date with its year; otherwise it is None and the report says "call date missing".
The WAV carries no date of its own, and the file's time on disk is when it was copied, not the call.

When Groq returns an error or cannot be reached, the file is reported "failed" with the HTTP status and
the provider's message (never the key), and nothing is cached, so the next build asks again. No retry.
"""
import hashlib
import json
import logging
import os
import re
from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx

import access
import config
from ingest import Chunk, images
from ingest.text import _report, doc_meta

log = logging.getLogger(__name__)

AUDIO_CACHE = config.APP_DIR / "cache" / "audio.json"
GROQ_TRANSCRIBE_URL = "https://api.groq.com/openai/v1/audio/transcriptions"
KEY_ENV = "GROQ_API_KEY"
WHISPER_TIMEOUT = 120  # seconds
AUDIO_TYPES = {".wav": "audio/wav", ".mp3": "audio/mpeg", ".m4a": "audio/mp4"}
MESSAGE_LIMIT = 300  # characters of the provider's error message kept in the report

# (audio bytes, file name) -> segments [{"start": s, "end": s, "text": str}]; raises TranscriptionError
Transcriber = Callable[[bytes, str], list[dict]]


class TranscriptionError(Exception):
    """Whisper gave no transcript; the message says why (HTTP status and provider message)."""


def load_audio(path: Path, transcribe: Transcriber | None = None) -> list[Chunk]:
    """One chunk per transcript segment: from the cache, else from transcribe, else from Groq Whisper.

    Returns [] when the key is missing ("needs key") or the transcription fails ("failed").
    """
    path = Path(path)
    found, verified = images.verified_entry(path)
    if found == images.VERIFIED:
        return _verified_chunks(path, verified)
    if found == images.HASH_MISMATCH:
        return images.mismatch_chunks(path)
    try:
        data = path.read_bytes()
    except OSError as e:
        _report(path, "failed", f"{type(e).__name__}: {e}")
        return []
    sha = hashlib.sha256(data).hexdigest()
    cache = _read_cache()
    entry = cache.get(path.name)
    if not entry or entry.get("sha256") != sha:
        settings = config.load()  # reads app/.env, so the key is in the environment
        key = os.environ.get(KEY_ENV, "")
        if transcribe is None:
            if not key:
                _report(path, "needs key")
                return []
            transcribe = _groq_transcriber(settings.whisper_model, key)
        try:
            raw = transcribe(data, path.name)
        except Exception as e:  # a provider error, a timeout, a bad reply: reported, never raised
            detail = str(e) if isinstance(e, TranscriptionError) else f"{type(e).__name__}: {e}"
            if key:
                detail = detail.replace(key, "[key withheld]")
            log.warning("transcription of %s failed: %s", path.name, detail)
            _report(path, "failed", detail)
            return []
        segments = [{"start": float(s["start"]), "end": float(s["end"]), "text": access.mask_all(s["text"].strip())}
                    for s in raw or [] if s.get("text", "").strip()]
        if not segments:
            _report(path, "failed", "empty transcript")
            return []
        entry = {"sha256": sha, "model": settings.whisper_model, "segments": segments,
                 "call_date": call_date([s["text"] for s in segments])}
        cache[path.name] = entry
        _write_cache(cache)
    return _chunks(path, entry)


def _verified_chunks(path: Path, entry: dict) -> list[Chunk]:
    """One chunk for the whole verified transcript (it carries no timestamps). The call date is read from it
    by call_date, as for a Whisper transcript: a date with no spoken year stays None."""
    said = images.verified_text(entry)
    meta = images.verified_meta(path, entry, said)
    when = call_date([said])
    if when is None:
        _report(path, "call date missing")
    meta.update(extraction="speech", stt_model=entry.get("transcribed_by") or images.VERIFIED, call_date=when)
    return [Chunk(path.name, "transcript", said, meta)]


def _chunks(path: Path, entry: dict) -> list[Chunk]:
    if entry["call_date"] is None:
        _report(path, "call date missing")
    meta = doc_meta(path, "\n".join(s["text"] for s in entry["segments"]))
    meta.update(extraction="speech", stt_model=entry["model"], call_date=entry["call_date"])
    return [Chunk(path.name, f"{_clock(s['start'])}-{_clock(s['end'])}", s["text"], dict(meta))
            for s in entry["segments"]]


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60:02d}:{whole % 60:02d}"


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
           "October", "November", "December"]
_UNITS = ["first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth"]
_ORDINALS = {w: i for i, w in enumerate(_UNITS + ["tenth", "eleventh", "twelfth", "thirteenth", "fourteenth",
                                                  "fifteenth", "sixteenth", "seventeenth", "eighteenth",
                                                  "nineteenth", "twentieth"], 1)}
_ORDINALS.update({f"twenty{sep}{w}": 20 + i for i, w in enumerate(_UNITS, 1) for sep in ("-", " ")})
_ORDINALS.update({"thirtieth": 30, "thirty-first": 31, "thirty first": 31})
_DAY = r"\d{1,2}(?:st|nd|rd|th)?|" + "|".join(sorted(_ORDINALS, key=len, reverse=True))
_MONTH = "|".join(_MONTHS)
_DATES = [
    re.compile(rf"(?i)\b(?:the\s+)?(?P<day>{_DAY})\s+(?:of\s+)?(?P<month>{_MONTH}),?\s+(?P<year>\d{{4}})\b"),
    re.compile(rf"(?i)\b(?P<month>{_MONTH})\s+(?:the\s+)?(?P<day>{_DAY}),?\s+(?P<year>\d{{4}})\b"),
]
_ABOUT_THE_CALL = re.compile(r"(?i)\b(?:today|today's|call|calling)\b")


def call_date(texts: list[str]) -> str | None:
    """The call's date as an ISO string, from the first sentence that is about the call and states a full
    date (day, month and year). None when no such sentence exists: a year or a day is never guessed, and
    a numeric date such as 04/12/2026 is not read, since its day/month order is ambiguous."""
    for sentence in re.split(r"(?<=[.?!])\s+", " ".join(texts)):
        if not _ABOUT_THE_CALL.search(sentence):
            continue
        for pattern in _DATES:
            if m := pattern.search(sentence):
                day = m["day"].lower()
                number = _ORDINALS.get(day) or int(re.match(r"\d+", day)[0])
                month = next(i for i, name in enumerate(_MONTHS, 1) if name.lower() == m["month"].lower())
                try:
                    return date(int(m["year"]), month, number).isoformat()
                except ValueError:  # "31 November" is not a date
                    continue
    return None


def _groq_transcriber(model: str, key: str) -> Transcriber:
    def transcribe(data: bytes, filename: str) -> list[dict]:
        mime = AUDIO_TYPES.get(Path(filename).suffix.lower(), "application/octet-stream")
        response = httpx.post(
            GROQ_TRANSCRIBE_URL,
            headers={"Authorization": f"Bearer {key}"},
            data={"model": model, "response_format": "verbose_json", "temperature": "0"},
            files={"file": (filename, data, mime)},
            timeout=WHISPER_TIMEOUT,
        )
        if response.status_code != 200:
            raise TranscriptionError(f"HTTP {response.status_code}: {_provider_message(response)}")
        return response.json().get("segments") or []

    return transcribe


def _provider_message(response: httpx.Response) -> str:
    try:
        message = response.json()["error"]["message"]
    except (ValueError, KeyError, TypeError):
        message = response.text
    return " ".join(str(message).split())[:MESSAGE_LIMIT]


def _read_cache() -> dict:
    try:
        data = json.loads(AUDIO_CACHE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write_cache(cache: dict) -> None:
    AUDIO_CACHE.parent.mkdir(parents=True, exist_ok=True)
    AUDIO_CACHE.write_text(json.dumps(cache, ensure_ascii=False, indent=1, sort_keys=True) + "\n", encoding="utf-8")
