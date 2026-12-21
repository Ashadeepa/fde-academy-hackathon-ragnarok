"""LaneSure claims assistant: POST /ask, plus an HTML UI at /ui.

Jev (TypeSafe System One) makes the judgments: what the question asks, whether to decline, which clause
decides it. Code does every lookup, every calculation and writes every answer, so the same question gets
the same answer and the same sources. See docs/architecture/.

Run (from the repository folder):
       pip install -r app/requirements.txt
       cp app/.env.example app/.env        then paste TYPESAFE_API_KEY into app/.env
       python app/app.py                   serves http://127.0.0.1:8000/ask and http://127.0.0.1:8000/ui
Test:  python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
       python tools/score.py --scorecard SCORECARD.md
"""
import os
import sys
import time

APP_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, APP_DIR)

# Read app/.env if it exists. A variable already set in the environment wins, so the hidden test's DATA_DIR applies.
_ENV = os.path.join(APP_DIR, ".env")
if os.path.exists(_ENV):
    for _line in open(_ENV, encoding="utf-8-sig"):
        _key, _eq, _val = _line.strip().partition("=")
        if _eq and not _key.startswith("#") and _val.strip():
            os.environ.setdefault(_key.strip(), _val.strip())

from fastapi import FastAPI, File, Form, HTTPException, UploadFile  # noqa: E402
from fastapi.responses import FileResponse, RedirectResponse, Response  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

import jev  # noqa: E402
import voice  # noqa: E402
from assistant import Assistant  # noqa: E402

DATA_DIR = os.environ.get("DATA_DIR", os.path.join(APP_DIR, "..", "data"))
_t = time.time()
ASSISTANT = Assistant(DATA_DIR)
_PROBLEMS = ASSISTANT.kb.health_check()
for _p in _PROBLEMS:
    print(f"WARNING rule table not parsed: {_p}")
_GAPS = ASSISTANT.kb.coverage_report()
for _g in _GAPS:
    print(f"WARNING rule-like text with no parsed effect: {_g['file']} {('para ' + str(_g['para'])) if _g['para'] else 'bulletin line'}: {_g['text']}")
print(f"indexed {len(ASSISTANT.kb.chunks)} chunks from {DATA_DIR} in {time.time() - _t:.1f}s; Jev {'on' if jev.enabled() else 'off (keyword fallback)'}")

jev.start_keepalive()  # warm the Jev connection in the background; the first cold connection is slow

app = FastAPI(title="LaneSure claims assistant · Odin's Ledger",
              description="Ask about LaneSure motor policies and claims. Jev judges, code computes. "
                          "Team Odin's Ledger: Ashadeepa Debnath, Divakaran Ramu, Sajitha Sivan, Nisad Ghogre. RAGnarök, FDE Academy Founding Summit.")


class User(BaseModel):
    id: str
    role: str


MAX_QUESTION = int(os.environ.get("MAX_QUESTION_CHARS", 2000))


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=MAX_QUESTION)  # an oversized or empty prompt is rejected with 422
    user: User
    conversation_id: str | None = None


@app.post("/ask")
def ask(req: Ask, response: Response, debug: bool = False):
    try:
        res = ASSISTANT.ask(req.question, req.user.model_dump(), req.conversation_id)
    except Exception as e:  # never send a stack trace or partial private data back
        print(f"/ask error: {type(e).__name__}: {e}")
        res = {"answer": "Sorry, I couldn't work that out. Please rephrase, or give the claim or policy number.", "value": None, "sources": [], "refused": False}
    path = res.pop("_path", "error")
    response.headers["X-Answer-Path"] = path  # how the answer was made, without exposing debug fields
    response.headers["X-Answer-Intent"] = str(res.get("debug", {}).get("intent", ""))
    if not debug:
        res.pop("debug", None)
    return res


class Speak(BaseModel):
    text: str
    language_code: str = "en-IN"


@app.post("/voice/stt")
async def voice_stt(file: UploadFile = File(...), mode: str = Form("transcribe")):
    """Speech in: Sarvam Saaras v4. Spoken claim, policy and garage IDs are normalised to their written form."""
    if not voice.enabled():
        raise HTTPException(503, "Sarvam is not configured (set SARVAM_API_KEY); the UI uses browser speech instead.")
    audio = await file.read()
    if len(audio) > 5_000_000:
        raise HTTPException(413, "Recording too long: keep a question under 30 seconds.")
    try:
        return voice.stt(audio, file.filename or "speech.webm", file.content_type or "audio/webm", mode if mode in ("transcribe", "translate", "codemix") else "transcribe")
    except Exception as e:
        print(f"/voice/stt error: {type(e).__name__}")
        raise HTTPException(502, "Speech-to-text failed. Try again, or type the question.")


@app.post("/voice/tts")
def voice_tts(req: Speak):
    """Speech out: Sarvam Bulbul v4 Flash, returned as WAV."""
    if not voice.enabled():
        raise HTTPException(503, "Sarvam is not configured (set SARVAM_API_KEY); the UI uses browser speech instead.")
    try:
        return Response(voice.tts(req.text, req.language_code), media_type="audio/wav")
    except Exception as e:
        print(f"/voice/tts error: {type(e).__name__}")
        raise HTTPException(502, "Text-to-speech failed.")


@app.get("/health")
def health():
    kb = ASSISTANT.kb
    return {"ok": True, "chunks": len(kb.chunks), "wordings": sorted(kb.wordings), "circulars": len(kb.circulars),
            "unreadable": sorted(kb.unreadable), "jev": jev.status(), "voice": "sarvam" if voice.enabled() else "browser", "memory": ASSISTANT.memory.status(), "pinecone": ASSISTANT.vectors.status(), "rules_ok": not _PROBLEMS, "rule_problems": _PROBLEMS, "unparsed_rule_text": _GAPS}


@app.get("/ui")
def ui():
    return FileResponse(os.path.join(APP_DIR, "static", "index.html"))


@app.get("/")
def root():
    return RedirectResponse("/ui")


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=int(os.environ.get("PORT", 8000)))
