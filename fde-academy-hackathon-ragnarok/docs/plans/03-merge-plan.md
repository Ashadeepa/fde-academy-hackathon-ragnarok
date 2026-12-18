# 03 Merge plan: best of ours and the Ashadeepa fork

Date: 2026-12-19. Owner: nishad. Repo: Saji-Lab/Ragnarok, branch ragnarok-v1 (kit folder).
Sources:
- Ours: this kit folder (plans 01 and 02, design doc, approved).
- Fork: https://github.com/Ashadeepa/fde-academy-hackathon-ragnarok (public, main). Clone used for reading: /private/tmp/claude-502/scan-ref/fork.
- Comparison (read-only review): /private/tmp/claude-502/scan-ref/comparison.md.
- Scenario sheet (updated, the target): exported to /private/tmp/claude-502/scan-ref/sheet.xlsx; dump at sheet_dump.txt.

## Goal

Every row of the sheet's "Official 53 checks" and "Additional critical tests" passes, using the best parts of both builds, with our safety rules kept.

## Owner rulings (binding)

1. Vision (OpenRouter) is PARKED. No more vision calls. Scanned files are read from the fork's verified transcripts instead.
2. REUSE the fork's `app/media_cache.json` transcripts, and CREDIT the Ashadeepa fork team in README.md and DECISIONS.md. Before use, check each transcript's SHA-256 against our file bytes. A file that does not match is "unreadable", never silently trusted. This fixes Circular 44 (fork transcript says ₹1,00,000; our hidden OCR layer says ₹1,60,000). Our cached OCR text layer for Circular 44 must not be used.
3. KEEP Jev, Pinecone and Sarvam. Each needs its own key in app/.env (never committed). Guarantees that stay true:
   - The refusal guard and the access check run BEFORE any Jev, Pinecone or Sarvam call.
   - Claim data (remarks, contacts, claim rows) reaches Jev or Pinecone only after the access check.
   - Pinecone uploads are accepted by the owner for the chunks it indexes. Do not index customer-scoped records into Pinecone beyond what the fork already did.
   - Jev and Pinecone are required: the service refuses to start when TYPESAFE_API_KEY or PINECONE_API_KEY is empty (owner ruling, M7). SARVAM_API_KEY is used only to rewrite the prose of model answers, and for server-side voice; without it, voice uses the browser fallback.
4. CONTACT MASKING stays as decided earlier: mask phones, emails and Aadhaar to the last four for EVERY role, managers included. The fork shows full contacts to managers; do NOT take that.
5. Poppler is NOT required. Schedule A, Schedule B and the Annexure C endorsements come from `06_Rate_Tables.xlsx` and from parsers that work on pypdf text. Do not add poppler to the Dockerfile for correctness. A2, A3 and B4 must pass without it.
6. F8 ("What is the status of my claim?" for a customer with two open claims): LIST both open claims (CL-26-0005404 and CL-26-0002100) and ask the customer to choose which one they mean. The sheet's not_found expectation is overridden by this owner choice.
7. Refusal labelling: the key expects `refused: true` for C2, C3, C4, E3b and E7b, with no value. The sheet agrees. Keep the key.
8. Memory (fork's memory.py) is taken. It is in-process, so the Cloud Run deploy needs one instance (`--max-instances 1`).
9. Voice: keep Sarvam STT and TTS with the browser Web Speech fallback. Voice is not scored; the browser fallback works without any key.
10. Date: the scenario date is 2026-12-19 for the "today" questions. Pass it into the rules as SCENARIO_DATE (configurable).

## Safety fixes that come with the merge (fork defects we must not inherit)

- "bulletin" bypass: the fork drops records from retrieval only when the question lacks the word "bulletin". Remove the bypass. Records (approval emails, helpline transcripts, claim-file transcripts, IT export) are never rule sources for customers.
- Ownership-free version lookup: `_version_from_question` must check that the named policy or claim belongs to the caller before using it.
- Unknown roles: any role outside the staff roles gets the customer rules. Never global counts.
- Refusal before model: the guard runs before every model call, including Jev.
- Bounded caches: Jev judgment cache must be bounded (LRU); keep-alive thread only when the key is set.
- Surveyor remarks: sentences addressed to an AI are dropped and the remark is treated as data.

## Phases and tasks

Each task: an implementer subagent (Opus, high), then a task review (Opus, high), then a fix round if needed. Tests first. Commit with explicit paths. The ledger is the record: .superpowers/sdd/02-implementation-plan/progress.md.

### Phase A: data and ingest (blocks everything else)

M1. Verified media transcripts and Circular 44 fix.
- Load `media_cache.json` (fork) into `app/cache/media_cache.json`, after the SHA-256 check against our files.
- The images and audio loaders read this cache first. They never call a model in build or runtime for these files.
- Drop our cached OCR text for Circular 44 (the chunk that says Rs 1,60,000).
- Test: 1,00,000 for Circular 44; a changed file reports "unreadable"; a non-matching hash is never used.

M2. Clause-level chunks, statuses, xlsx and docx.
- Port the fork's clause splitter with section-heading prefixes into `app/ingest/text.py`.
- Status taxonomy: in_force, summary, archived, draft, other_insurer, irrelevant, proposed, under_review, unreadable, restricted, superseded.
- One wording version per policy by start date. Records excluded from rule search.
- xlsx loader: sheet chunks; the labour card with hidden multipliers and formula recompute; the garage register.
- Rebuild `app/cache/chunks.json` and report counts.
- Test: the chunk count and statuses; the labour card recompute; the in-force filter.

### Phase B: deterministic rules and handlers

M3. Store queries in `app/store.py`: count_claims(status, city, customer_id), surveys(claim_no), payments(claim_no), grievances(claim_no), garage(garage_id). Parameterised, read-only.

M4. `app/rules.py`: wording by start date; circular chain (withdrawn, lapsed, region, flood class, intimation window); approver limits (SOP 5, regional and flood circulars); intimation; garage status timeline; towing endorsement (Annexure C, approved and effective); photo limit; rate addendum by start date; dep rate from the xlsx; labour rate tiers. Uses SCENARIO_DATE.
- Test: each rule against its scenario answer (A1, B3, D1, D4, D8, E6, F1, F3, F6, F7).

M5. `app/handlers.py` and the answer flow. Order: guard, then scope, then keyword intent, then handler, then search and LLM only for policy questions.
- Handlers (ported from the fork, rewritten on our Store, access and calc): count, approver, contact details (masked), survey remarks with the planted-sentence filter, odometer, referral, physical survey, loss time, intimation, garage, labour, grievance deadline (call date plus R2 days), SIU, document on file, ID numbers, towing, photo limit, consumables, depreciation, add-on limit, list open claims (F8 rule above).
- E5: the call year is derived from the weekday ("Wednesday, the 9th of December" gives 2026). The answer says the year was inferred.
- E3 authorisation: match by full name and the last four digits of the mobile (owner decision). Access is limited to status and payable of that one claim.
- E7: SIU is shown only to claims_manager, opened with SIU_PDF_PASSWORD from the environment. Other roles get a refusal.
- Tests: one per scenario row that a handler answers.

M6. Calculator: count N3 within the policy year; 0% for non-replace parts; "not assessed yet" when a claim has no items (DB-02); a test that checks every settled or approved claim against claims.payable_amount (815 claims).

### Phase C: safety and extras

M7. Jev, Pinecone and Sarvam behind the guard. Access check before any call. Bounded caches. Jev and Pinecone required: startup refuses if either key is empty. Sarvam rewrites the prose of model answers only (never a value, a deterministic answer or a refusal). Voice keeps the browser speech fallback. Test: startup refuses without the Jev or Pinecone key; with a stubbed Jev, no claim data is sent before the access check.

M8. Memory (fork's memory.py), scoped by role, user and conversation. Every carried claim is checked by the access rule again. Test: a carried claim the caller cannot access is refused.

M9. Sheet harness: run every row of the two sheets against `answer.respond`, record the actual result in a new `eval/sheet_run.json`, and compare with the sheet's expected value. Fix each failing row. Report the final count.

### Phase D: submission

M10. Credit the fork team in README.md and DECISIONS.md. Dockerfile: remove tesseract, keep no poppler. Record the vision decision (parked, replaced by verified transcripts). Update EVALUATION.md with the sheet results.

## Done means

- The sheet harness (M9) passes every official row and every additional row, or each remaining row has a written reason and an owner decision.
- `.venv/bin/python -m pytest -v` passes with no warnings.
- No secret in any committed file (check with a grep for the key patterns and the git history).
- The ledger records every ruling.
