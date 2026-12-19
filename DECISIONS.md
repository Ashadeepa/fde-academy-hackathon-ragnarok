# Decision log

## Decision 1: Jev makes judgments; code computes every number and writes every sentence
- **Context:** The pack warns that language models slip on sums, and every answer needs a clause-level source. A generative answer writer can produce a plausible but wrong amount or an invented citation.
- **Options:**
  1. A generative LLM drafts answers from retrieved context.
  2. A generative LLM with code-computed amounts pasted in.
  3. TypeSafe Jev for typed judgments (intent Choice, decline Nouls, clause rerank Nouls) with deterministic handlers and templates.
- **Chosen because:** Every number and source comes from code, so it is reproducible and auditable. The payable calculator matches all 815 approved amounts and the approver logic all 815 recorded approvers. Jev returns probabilities that code thresholds, instead of text to parse.
- **Trade-off:** Answers are templated and less conversational, and open questions are answered by quoting the deciding clause rather than paraphrasing it. Each new kind of question needs a handler or falls back to the clause quote.
- **Revisit when:** Judges' unseen questions show many open "explain" questions where a quote is not enough.
- **Revisited:** a quoted clause read poorly, so document questions now get a generated answer (`app/generate.py`, Sarvam Token Factory `glm5.3-flash`, about 0.5 to 1 s). It is grounded in the top 1 to 3 clauses and accepted only if its citations and every number check out against those clauses. Scenario points are unchanged.

## Decision 2: Rules are parsed from the documents at startup, not hard-coded
- **Context:** The hidden test points `DATA_DIR` at a changed data room. Hard-coded rates or circular effects would silently answer from the old rules.
- **Options:**
  1. Hard-code the rate tables and circular effects.
  2. Parse them with patterns from the documents on every start.
  3. Ask a model to extract them.
- **Chosen because:** Parsing is deterministic and fast (1.5 s for 650 chunks), and each parsed effect keeps its file and paragraph for the citation. The parsers cover rule types, not files: any circular with "a Claims Executive approves a payable amount up to ₹X", any relief, photo-limit, withdrawal or lapse clause, and any bulletin garage event, including corrections.
- **Trade-off:** A circular with a new kind of effect, or very different wording, is indexed for retrieval but not applied as a structured rule.
- **Revisit when:** The startup log shows circulars with no parsed effects whose subject is a rule change. Then add a Jev Choice to classify each paragraph's effect.

## Decision 3: Scans and images are read from verified, hash-keyed transcripts, never from their OCR text layer
- **Context:** Scanned circular LS/CL/2026/44 carries an embedded OCR layer that says ₹1,60,000, while the scan itself says ₹1,00,000. Trusting the layer flips scenario E1 and every West-3 flood approval in December.
- **Options:**
  1. Use the PDF's text layer.
  2. Run Tesseract at startup.
  3. Transcribe once, verify against the image, and cache by SHA-256.
- **Chosen because:** It is the only option that gets E1 right, and it costs nothing at runtime. The hash key means a changed or new scan is never answered from a stale transcript. The assistant instead says it cannot read the file (manual 2.8), which is the behaviour the manual requires.
- **Trade-off:** A new scan needs a transcription step before it can be answered.
- **Revisit when:** The data room receives scans regularly. Then add Tesseract with a vision-model fallback, plus a Jev Noul checking each extracted figure against a crop of the image.

## Decision 4: Metadata filters before ranking, then rerank
- **Context:** Three wording versions share clause numbers, and drafts, the archive and another insurer's wording reuse LaneSure's clause numbers (C4A, F1, G2) with different values.
- **Options:**
  1. Pure BM25.
  2. BM25 plus embeddings.
  3. BM25 with status, version and source-type filters, followed by a Jev Noul rerank.
- **Chosen because:** On 20 labelled questions, recall@5 went from 70% (raw BM25) to 80% (status filter) to 100% (version and source-type filters plus section headings on chunks). Most errors were wrong-document errors, not wrong-wording errors, so filters beat embeddings here.
- **Trade-off:** No semantic matching beyond a small synonym list when Jev is off. Hinglish and loose paraphrase depend on the specific handlers or on Jev.
- **Revisit when:** Questions in other languages or loose paraphrase show recall drops in `eval/retrieval_recall.py`.

## Decision 5: Conversation memory in Upstash Redis, with an in-process fallback
- **Context:** Cloud Run can start several instances, and a follow-up ("And how much will it pay?") has to find the claim from the previous turn on whichever instance serves it. In-process memory also vanishes on a restart.
- **Options:**
  1. In-process memory and a single instance.
  2. Sticky sessions.
  3. Redis.
- **Chosen because:** Upstash is free, speaks plain HTTPS (no extra library, no VPC), and a conversation survived a server restart and was read by a different instance in our tests. Keys are scoped by role, user and conversation, and expire after 2 hours.
- **Trade-off:** One more external service. If Redis is down, memory falls back to in-process for 30 seconds at a time, so a follow-up may lose its context on another instance, but nothing fails.
- **Revisit when:** Redis latency shows up in the answer time (it adds one round trip per turn), or conversations need to live longer than 2 hours.

## Decision 6: Learn from a second build instead of defending ours
- **Context:** A teammate built a separate version. Rather than pick one, we ran his 25 questions through ours and read his notes on what the safe design is.
- **Options:** keep ours as is; switch to his code; port his ideas into ours.
- **Chosen because:** switching would mean a rewrite of what was already deployed and scoring 110 of 110. His questions exposed 10 real gaps and his notes named four shared defects; fixing them lifted his questions from 15 of 25 to 23 of 25 on the live service with the official score unchanged.
- **Trade-off:** We did not take his strict input allowlist (it would reject valid questions with curly apostrophes or accented letters) or his masking of managers' contact details (the API contract says managers see them in full).
- **Revisit when:** The judges' unseen questions show a class we still miss. `eval/test_ported.py` is where the next one goes.
