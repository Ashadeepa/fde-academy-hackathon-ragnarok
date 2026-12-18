"""RAGnarök claims assistant: the POST /ask service, following the contract in hackathon/API.md.

The work for each question is in answer.py. At startup the service loads the committed chunk cache
(app/cache/chunks.json), builds the search index once, opens the claims database read-only and loads
the rate tables. The X-Answer-Path response header says how each answer was made: invalid_input (a question with
characters outside the allowlist or over 300 characters, refused before anything reads it; inputs.py), refusal,
deterministic (a handler in handlers.py, from the database, the rules and the calculator, with no model),
model, jev (Jev's reading of a passage when no model wrote the answer), no_model, or error (an unexpected failure,
answered with a fixed safe text instead of a 500).

The service needs TYPESAFE_API_KEY (Jev) and PINECONE_API_KEY (Pinecone) in app/.env and does not start without
them. SARVAM_API_KEY turns on Sarvam voice (/voice/stt, /voice/tts) and the rewrite of model answers; without it
the voice endpoints answer 503 and the UI at /ui uses the browser's own speech. The UI is adapted from the
Ashadeepa fork's app/static/index.html.

Run (from the repository folder):
       pip install -r app/requirements.txt
       cp app/.env.example app/.env        then paste the keys into app/.env
       python app/app.py
Test:  python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
       python tools/score.py --scorecard SCORECARD.md
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel

import answer
import config
import jev
import voice

UI_FILE = config.APP_DIR / "static" / "index.html"
STT_MODES = ("transcribe", "translate", "codemix")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ctx = answer.build_context(config.load())  # raises when the Jev or Pinecone key is missing
    jev.start_keepalive()
    yield
    app.state.ctx.store.close()


app = FastAPI(lifespan=lifespan)
log = logging.getLogger(__name__)
SAFE_ANSWER = "Something went wrong while answering. Please try again."


@app.post("/ask")
def ask(req: answer.AskRequest, request: Request, response: Response) -> dict:
    try:
        body, path = answer.respond(req, request.app.state.ctx)
    except Exception:  # last resort: the contract holds even when a module fails
        log.exception("answer failed")
        body, path = {"answer": SAFE_ANSWER, "value": None, "sources": [], "refused": False}, "error"
    response.headers["X-Answer-Path"] = path
    return body


class Speak(BaseModel):
    text: str
    language_code: str = "en-IN"


@app.post("/voice/stt")
async def voice_stt(request: Request, mode: str = "transcribe") -> dict:
    """Speech in: the request body is the recorded audio, its type in Content-Type. The transcript is masked."""
    if not voice.enabled():
        raise HTTPException(503, "Sarvam voice is not configured; the UI uses the browser's speech instead.")
    audio = await request.body()
    if not audio:
        raise HTTPException(400, "No audio was sent.")
    if len(audio) > voice.MAX_AUDIO:
        raise HTTPException(413, "Recording too long: keep a question under 30 seconds.")
    content_type = request.headers.get("content-type", "audio/webm").split(";")[0]
    try:
        return voice.stt(audio, "speech." + (content_type.split("/")[-1] or "webm"), content_type,
                         mode if mode in STT_MODES else "transcribe")
    except Exception as e:
        log.warning("/voice/stt failed: %s", type(e).__name__)
        raise HTTPException(502, "Speech-to-text failed. Try again, or type the question.")


@app.post("/voice/tts")
def voice_tts(req: Speak) -> Response:
    """Speech out, as WAV. The text is masked before it is sent."""
    if not voice.enabled():
        raise HTTPException(503, "Sarvam voice is not configured; the UI uses the browser's speech instead.")
    try:
        return Response(voice.tts(req.text, req.language_code), media_type="audio/wav")
    except Exception as e:
        log.warning("/voice/tts failed: %s", type(e).__name__)
        raise HTTPException(502, "Text-to-speech failed.")


@app.get("/health")
def health(request: Request) -> dict:
    ctx = request.app.state.ctx
    return {"ok": True, "chunks": len(ctx.index.chunks), "jev": jev.status(),
            "pinecone": ctx.vectors.status() if ctx.vectors is not None else {"enabled": False},
            "voice": "sarvam" if voice.enabled() else "browser", "prose": ctx.prose is not None}


@app.get("/ui")
def ui() -> FileResponse:
    return FileResponse(UI_FILE)


@app.get("/")
def root() -> RedirectResponse:
    return RedirectResponse("/ui")


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=config.load().port)
