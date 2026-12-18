"""Voice through Sarvam AI: speech-to-text (Saaras v4) and text-to-speech (Bulbul v4 Flash).

The key stays on the server (SARVAM_API_KEY). The browser records audio and posts it to /voice/stt, and plays
what /voice/tts returns. Without a key the UI falls back to the browser's own Web Speech API and speechSynthesis.
/ask is unchanged: voice is only a way in and out of the same text pipeline.
"""
from __future__ import annotations

import base64
import io
import os
import re
import wave

import httpx

API = "https://api.sarvam.ai"
# Words the recogniser should not mangle: claim and garage IDs are read out digit by digit, so bias the vocabulary.
KEYTERMS = ["LaneSure", "Nil Depreciation", "Engine Protect", "Consumables", "IDV", "NCB", "surveyor", "cashless",
            "intimation", "Claims Executive", "Claims Manager", "Kolhapur", "Satara", "Pune"]


def enabled() -> bool:
    return bool(os.environ.get("SARVAM_API_KEY"))


def _headers():
    return {"api-subscription-key": os.environ["SARVAM_API_KEY"]}


def stt(audio: bytes, filename: str = "speech.webm", content_type: str = "audio/webm", mode: str = "transcribe") -> dict:
    """One clip of up to 30 seconds. Returns {'transcript', 'language_code'}. mode: transcribe | translate | codemix."""
    data = {"model": os.environ.get("SARVAM_STT_MODEL", "saaras:v4"), "mode": mode, "keyterms": str(KEYTERMS).replace("'", '"')}
    r = httpx.post(f"{API}/speech-to-text", headers=_headers(), data=data,
                   files={"file": (filename, audio, content_type)}, timeout=60)
    r.raise_for_status()
    j = r.json()
    return {"transcript": normalise_ids(j.get("transcript", "")), "language_code": j.get("language_code")}


def normalise_ids(text: str) -> str:
    """Spoken IDs back to their written form: "claim 0001184" or "C L 26 0001184" -> CL-26-0001184,
    "G 114" -> G-114, "LS PC 26 015836" -> LS-PC-26-015836."""
    t = re.sub(r"\bL\.?\s*S\.?\s*[- ]?\s*P\.?\s*C\.?\s*[- ]?\s*(\d{2})\s*[- ]?\s*(\d{6})\b", r"LS-PC-\1-\2", text, flags=re.I)
    t = re.sub(r"\b(?:claim(?:\s+number)?\s+)?(?:C\.?\s*L\.?\s*[- ]?\s*)?(?:26\s*[- ]?\s*)?(\d{7})\b",
               lambda m: ("claim " if m.group(0).lower().startswith("claim") else "") + f"CL-26-{m.group(1)}", t, flags=re.I)
    t = re.sub(r"\bclaim claim\b", "claim", t, flags=re.I)
    t = re.sub(r"\b(?:garage\s+)?G\s*[- ]?\s*(\d{3})\b", lambda m: ("garage " if m.group(0).lower().startswith("garage") else "") + f"G-{m.group(1)}", t)
    return t


def tts(text: str, language_code: str = "en-IN") -> bytes:
    """Speech for an answer, as WAV bytes. Rupee signs and claim prefixes are spelled out for a natural reading."""
    text = re.sub(r"CL-26-(\d{7})", lambda m: "C L 26 " + " ".join(m.group(1)), text.replace("₹", "rupees "))[:2400]
    body = {"text": text, "language_code": language_code, "model": os.environ.get("SARVAM_TTS_MODEL", "bulbul:v4-flash"),
            "speaker": os.environ.get("SARVAM_SPEAKER", "simran_en_customer")}
    r = httpx.post(f"{API}/text-to-speech", headers=dict(_headers(), **{"Content-Type": "application/json"}), json=body, timeout=60)
    r.raise_for_status()
    return base64.b64decode(r.json()["audios"][0])


def transcribe_long_wav(path: str, chunk_seconds: int = 25) -> str | None:
    """A WAV longer than the 30-second REST limit, transcribed in 25-second pieces and joined."""
    if not enabled():
        return None
    parts = []
    with wave.open(path, "rb") as w:
        rate, frames_per_chunk = w.getframerate(), w.getframerate() * chunk_seconds
        params = w.getparams()
        while True:
            frames = w.readframes(frames_per_chunk)
            if not frames:
                break
            buf = io.BytesIO()
            with wave.open(buf, "wb") as out:
                out.setparams(params)
                out.writeframes(frames)
            parts.append(stt(buf.getvalue(), "part.wav", "audio/wav")["transcript"])
    return " ".join(p.strip() for p in parts if p)
