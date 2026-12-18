"""RAGnarök claims assistant: the POST /ask service, following the contract in hackathon/API.md.

The work for each question is in answer.py. At startup the service loads the committed chunk cache
(app/cache/chunks.json), builds the search index once, opens the claims database read-only and loads
the rate tables. The X-Answer-Path response header says how each answer was made: refusal,
deterministic (a handler in handlers.py, from the database, the rules and the calculator, with no model),
model, no_model, or error (an unexpected failure, answered with a fixed safe text instead of a 500).

Run (from the repository folder):
       pip install -r app/requirements.txt
       cp app/.env.example app/.env        then paste a free key into app/.env
       python app/app.py
Test:  python tools/runner.py --url http://127.0.0.1:8000/ask --questions scenarios/questions.jsonl --out answers.jsonl
       python tools/score.py --scorecard SCORECARD.md
"""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response

import answer
import config


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ctx = answer.build_context(config.load())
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


if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO)
    uvicorn.run(app, host="0.0.0.0", port=config.load().port)
