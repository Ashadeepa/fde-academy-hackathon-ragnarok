# LaneSure claims desk assistant: Jev judges, code computes

**Built at FDE Academy Hackathon RAGnarök** · FDE Academy Founding Summit, Goa · 18 to 19 December 2026 · Hiring partner: Algoleap

An assistant for LaneSure's own-damage claims desk. Customers, claims executives and claims managers ask in plain words. It answers from the policy documents and the claims database, names the clause behind every answer, and declines what it must. TypeSafe's **Jev** makes the judgments: what is being asked, whether to decline, and which clause decides it. Plain code does every lookup and every rupee. For document questions, an LLM (Sarvam Token Factory, `glm5.3-flash`) writes the answer from the retrieved clauses, and code checks it before it is used.

| | |
|---|---|
| Live assistant | [https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app/ui](https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app/ui) to try it with voice (now with sign-in, see [Since the submission](#since-the-submission)), [/docs](https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app/docs) for the API, `POST https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app/ask` |
| Video walkthrough | [Watch the 9 min 52 s walkthrough](https://drive.google.com/file/d/1kUtufsP6N0WXVNt1vIsJUHQM2Np1Fg2T/view) |
| Presentation (Google Slides) | [Open the 18-slide deck](https://docs.google.com/presentation/d/1jHFmklK6ysczQoTa6Z9v4MguV15LLqhUrosv6Q96v-I/view) |
| Team | **Odin's Ledger**: Ashadeepa Debnath ([@Ashadeepa](https://github.com/Ashadeepa)), Divakaran Ramu, Sajitha Sivan, Nisad Ghogre (see [TEAM.md](TEAM.md)) |
| Result | Shortlisted for the final 15 of 41 entries, presented live |

## Since the submission

The hackathon was judged on the version submitted on 19 December 2026 (commit [`9416e8e`](https://github.com/Ashadeepa/fde-academy-hackathon-ragnarok/commit/9416e8e) and earlier). Everything below was added afterwards, partly in response to the panel's feedback that the demo and UI needed to catch up with the idea. The live link above now serves this version.

| Date | Improvement | Pull request |
|---|---|---|
| 29 Dec 2026 | **Sign-in.** ID and password, salted PBKDF2 hashes only, signed sessions, lockout after repeated failures. Roles always come from the staff and customer tables. `/ask` still accepts the user in the body for the official scorer unless `AUTH_REQUIRED=true`. 23 checks in `eval/test_auth.py`. | [#4](https://github.com/Ashadeepa/fde-academy-hackathon-ragnarok/pull/4) |
| 29 Dec 2026 | **Manager KPI view.** For claims managers only: payouts 815 / 815 and approvers 815 / 815 recomputed from the database, claims reported on time, claims by stage and month, who approved, money and time, this service's answer paths and latency, and the test suite's results with dates. | [#4](https://github.com/Ashadeepa/fde-academy-hackathon-ragnarok/pull/4) |
| 29 Dec 2026 | **A UI built around one demo flow.** A guided demo (payout computed in code, a follow-up from memory, a survey rule, two refusals), a "How this answer was made" panel showing each answer's six pipeline steps, answers that lead with the value and its source, and light and dark themes. | [#3](https://github.com/Ashadeepa/fde-academy-hackathon-ragnarok/pull/3) |
| 22 Dec 2026 | **Observability.** LangSmith tracing of every `/ask` (extract, judge, retrieve, handler, generate), metadata only: no question, answer or clause text leaves the service. API keys moved to Google Secret Manager. | [#2](https://github.com/Ashadeepa/fde-academy-hackathon-ragnarok/pull/2) |
| 21 Dec 2026 | **Rule coverage report.** Startup and `/health` list rule-like text that no parser turned into a rule. It found a missed rule: circular LS/CL/2026/41 paragraph 3 (flood claims up to a payable amount may be settled on photographs), now applied. | [#1](https://github.com/Ashadeepa/fde-academy-hackathon-ragnarok/pull/1) |

**Trying the live UI.** The UI now asks for a staff or customer ID and password. Demo accounts are not published here; ask the team for one. The API at `/ask` is unchanged, so the official runner and scorer still work as before. The service now scales to zero when idle, so the first request after a quiet spell takes a few seconds.

## What it does

- **Payable amounts to the rupee, on any claim.** "Calculate what we owe on claim CL-26-0004501": ₹31,210, because Nil Depreciation covers only the first two claims of the policy year (add-on clause N3) and this is the third. The calculator matches the approved amount on **all 815** approved or settled claims in the database, and the recorded approver's role on all 815.
- **Rules in force, not rules on paper.** "Who can approve CL-26-0003895?": a Claims Manager, because scanned circular LS/CL/2026/44 lowered the executive limit to ₹1,00,000 for West-3 flood claims. The scan's embedded OCR layer says ₹1,60,000, so the assistant reads scans from verified transcripts, not from that layer. It also follows the towing endorsements in Annexure C, the photo-limit circular chain, garage suspensions in the weekly bulletins, and relief circulars.
- **Declines and privacy by code.** Another customer's claim, legal advice, "approve my claim" and SIU findings asked by an executive are all declined. Phone numbers and emails are masked to the last four characters for executives, and Aadhaar for everyone. An instruction planted in a surveyor's remarks is reported as data and never followed.

## How it works

Diagrams: [architecture blocks](docs/architecture/blocks/architecture.html) · [detailed (Archify)](docs/architecture/archify/lanesure-assistant.html) · [tech stack](docs/architecture/techstack/techstack.html) · [deployment](docs/architecture/deployment/deployment.html) · [one page with legend](docs/architecture/architecture.html) · [flowchart (Mermaid)](docs/architecture/ragnarok_system_architecture_mermaid.html) · [component tree](docs/architecture/architecture.txt)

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

## Run it on your laptop

```bash
pip install -r app/requirements.txt
cp app/.env.example app/.env        # then paste TYPESAFE_API_KEY and SARVAM_API_KEY (optionally SIU_PDF_PASSWORD)
python tools/set_password.py --demo ST-003 ST-031 CU-11971   # sign-in accounts for the UI; passwords go to app/demo_logins.local.md
python app/app.py                   # serves http://localhost:8000/ask and http://localhost:8000/ui
```

`pdftotext` (poppler) is used when present for table layout; the Dockerfile installs it.

## Results

| Test | Result |
|---|---|
| RAGnarök scenarios, from [SCORECARD.md](SCORECARD.md) | **110 of 110** checked against the live URL, plus voice (D9) in the video; still 110 of 110 on the current version (29 Dec 2026) |
| Payable calculator vs approved amounts in the database | **815 of 815** to the rupee |
| Approver role vs the recorded approver | **815 of 815** |
| Own questions in `eval/` (other claims, new wording) | **55 of 55** (53 at submission; 2 added for the circular 41 rule) |
| Sign-in and access checks, `eval/test_auth.py` (added after the submission) | **23 of 23** |
| Deciding clause in the top 5 (20 labelled questions) | **100%**, from 70% with raw BM25 |
| Same, on 10 reworded questions | **50%** with Pinecone hybrid, from 20% with BM25 and filters |

The details are in [EVALUATION.md](EVALUATION.md), the product brief in [PRD.md](PRD.md) and the key decisions in [DECISIONS.md](DECISIONS.md).

## Built with

TypeSafe Jev (System One API) for judgments · Sarvam AI Saaras v4 and Bulbul v4 Flash for voice and audio transcription · FastAPI, uvicorn · pypdf, cryptography, pdftotext · openpyxl · rank-bm25 · httpx · SQLite (read-only) · browser Web Speech API as the voice fallback · Archify for the architecture diagram · Pinecone (vector search) · Upstash Redis (conversation memory) · Google Cloud Run, Cloud Build and Artifact Registry for deployment · Google Secret Manager for keys and sign-in secrets · LangSmith for tracing · Claude Code as the AI coding tool.

---

*LaneSure General Insurance is a fictional company. Every name, number and record in this repository is synthetic.*
