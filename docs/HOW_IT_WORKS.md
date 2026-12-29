# How it works

The detail behind the [README](../README.md): the pipeline, ingestion, rules, Jev, memory, LLM answers and voice. Results and how they were measured are in [EVALUATION.md](../EVALUATION.md); the key choices are in [DECISIONS.md](../DECISIONS.md).


Diagrams: [architecture blocks](architecture/blocks/architecture.html) · [detailed (Archify)](architecture/archify/lanesure-assistant.html) · [tech stack](architecture/techstack/techstack.html) · [deployment](architecture/deployment/deployment.html) · [one page with legend](architecture/architecture.html) · [flowchart (Mermaid)](architecture/ragnarok_system_architecture_mermaid.html) · [component tree](architecture/architecture.txt)

```mermaid
flowchart LR
    C([Customer]) --> A
    E([Claims executive]) --> A
    M([Claims manager]) --> A
    UI["HTML UI /ui<br/>voice in and out"] --> A
    A["POST /ask"] --> X["Entity extraction<br/>+ conversation memory"]
    X -.-> RD[("Upstash Redis<br/>memory, 2 h TTL")]
    X --> J{{"Jev judgment pass<br/>Choice: intent · Nouls: declines"}}
    J --> G["Policy guard<br/>role vs staff table · ownership · authorisation · SIU"]
    G -- decline --> P
    G --> R["Rules engine<br/>C8 payable · approver · intimation<br/>garages · towing · labour · survey"]
    G --> S["Read-only SQL<br/>fixed SELECTs, role filter first"]
    G --> D["Clause retrieval<br/>BM25 + in-force filter"] --> RR{{"Jev rerank<br/>Noul per clause"}}
    R --> W["Answer composer<br/>templates · typed value · sources"]
    S --> W
    RR --> W
    W --> P["Post-guard<br/>masking"] --> A
    I["Ingest at startup<br/>PDF · Word · Excel · CSV · media cache"] --> K[("Clause index<br/>+ rule tables")]
    K --> R
    K --> D
    DB[("SQLite, mode=ro")] --> R
    DB --> S
```

- **Ingestion** (`app/ingest.py`) reads `DATA_DIR` at startup in about 1.5 s, so a changed data room changes the answers:
  - PDFs through pdftotext, keeping table columns.
  - Word through its XML, with tracked changes kept apart as proposals (manual 2.4).
  - Excel through openpyxl, recomputing formulas saved without values from the hidden Multipliers sheet, and ignoring the very-hidden superseded sheet.
  - The IT export through encoding detection.
  - Scans, the handwritten field note, the chat screenshot and the rate image through `app/media_cache.json`: verified transcripts keyed by SHA-256, so a changed file is never read from a stale transcript.
  - Audio through Whisper on Groq, cached the same way.
  - Damaged and illegible files are recorded as unreadable (manual 2.8).
- **Chunks** are clauses and sections. Each carries its section heading, file, locator, document type, wording version, effective dates, status (`in_force`, `draft`, `archived`, `proposed`, `under_review`, `other_insurer`, `summary`, `unreadable`) and authority rank. `_archive`, drafts and other insurers' papers are indexed but never used as rules.
- **Rules are parsed from the documents**, not typed in: Schedule A and B per wording version, the F1 limit, the C4A cap, the C7 threshold, SOP limits, the Metro City list, regions, the towing limits and endorsement register, the circulars' effects (relief, approval limits, photo limits, withdrawals, lapses), and the garage events, including corrections.
- **Jev** (`app/jev.py`) is used where code can't decide, and in at most one System One request per question (speculative fan-out).
  - A question with a clear deterministic route (a claim ID with payable, status or approver; a garage; towing; and so on) skips Jev and answers in milliseconds.
  - An open document question gets one request holding everything it might need: a Choice over 24 intents, four decline Nouls, a "does this passage state the rule?" Noul and a "read from this passage, is the answer yes?" Noul per retrieved clause, and an "answerable at all?" Noul (no means `not_found`).
  - Code applies the thresholds. A decline takes the stronger of Jev's and the rule-based routing's signals.
  - `JEV_MODE=always` sends every question to Jev. Without a key, rule-based routing takes over.
- **Conversation memory** (`app/memory.py`) is scoped to role, user ID and conversation ID, so a reused conversation ID never shares another person's context. It expires after 2 hours and keeps at most 5,000 conversations.
  - A follow-up ("and…", "what about…", "it", or a short question without its own topic) takes the missing claim, policy, garage, city or part from earlier turns.
  - "And on a policy that starts today?" also inherits the last question's intent.
  - A carried claim still passes the access check.
- **Augmented answers** (`app/generate.py`) for document questions: the LLM sees only the top clauses, labelled [p1] to [p3], and answers in plain English with citations. Code rejects the draft, and keeps the quoted clause, if:
  - it cites a passage it wasn't given
  - it uses any number that isn't in those passages
  - its yes/no disagrees with the value code worked out
  - it says NOT_FOUND

  The scored value and sources stay deterministic. Amounts, approvers and dates are never written by the LLM.
- **Voice** (`app/voice.py`) uses Sarvam AI. Speech in goes through Saaras v4, which handles Hinglish and code-mixed speech; spoken IDs like "claim zero zero zero one one eight four" come back as `CL-26-0001184`. Speech out goes through Bulbul v4 Flash, in an Indian English voice.
  - The key stays on the server behind `/voice/stt` and `/voice/tts`, and `/ask` is unchanged.
  - Without `SARVAM_API_KEY` the UI uses the browser's Web Speech API and speechSynthesis.
  - Sarvam also transcribed the 79-second helpline recording in 25-second pieces. The transcript is cached by file hash.

## Built with

TypeSafe Jev (System One API) for judgments · Sarvam AI Saaras v4 and Bulbul v4 Flash for voice and audio transcription · FastAPI, uvicorn · pypdf, cryptography, pdftotext · openpyxl · rank-bm25 · httpx · SQLite (read-only) · browser Web Speech API as the voice fallback · Archify for the architecture diagram · Pinecone (vector search) · Upstash Redis (conversation memory) · Google Cloud Run, Cloud Build and Artifact Registry for deployment · Google Secret Manager for keys and sign-in secrets · LangSmith for tracing · Claude Code as the AI coding tool.
