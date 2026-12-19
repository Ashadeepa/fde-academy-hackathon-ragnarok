# Evaluation

Numbers were measured on 18 to 19 December 2026. Retrieval and the own-question sets ran with rule-based routing instead of Jev; the scenario score ran against the live server with Jev warm, Pinecone hybrid retrieval and LLM-written document answers.

## 1. Scenario points

`python tools/runner.py --url http://127.0.0.1:8000/ask ... && python tools/score.py --scorecard SCORECARD.md`

**110 of 110 checked points** (Level 1: 7 of 7, Level 2: 28 of 28, Level 3: 51 of 51, Level 4: 24 of 24), plus D9 voice in the video. Median answer time: 3 ms; document questions that go to Jev and the LLM take about 1 s.

E5 (helpline recording) and E7 (SIU file) now pass: the recording is transcribed once by Sarvam and cached by hash, and the SIU file opens with `SIU_PDF_PASSWORD`, for managers only.

## 2. Beyond the scenarios: our own tests (`eval/`)

| Test | Result | How |
|---|---|---|
| Payable calculator vs `claims.payable_amount` | **815 of 815** to the rupee | every approved or settled claim |
| Approver role vs the recorded approver's role | **815 of 815** | `rules.approver` for every approved claim |
| Own question set: 15 payable amounts, 8 approvers, 6 customer statuses, 4 cross-customer refusals, 4 counts, 16 rule questions in new words | **53 of 53** | `python eval/make_own_set.py && python eval/run_inprocess.py --questions eval/own_questions.jsonl --key eval/own_key.jsonl` |
| Leak check over all 53 scenario answers | 0 full phone numbers, 0 Aadhaar numbers, 0 planted-instruction text, 0 SIU password | grep over `answers.jsonl` |

The claim questions use claims the scenarios never mention (fixed random seed), with ground truth read directly from the database.

## 3. Retrieval: is the deciding clause in the top 5?

`python eval/retrieval_recall.py`: 20 document questions, each labelled with the one clause that decides it.

| Setting | recall@1 | recall@5 |
|---|---|---|
| Raw BM25 over every chunk | 30% | 70% |
| + drop chunks not in force (draft, archive, proposed, under review, other insurer, summaries) | 35% | 80% |
| + one governing wording version (clause A2), and records and bulletins not used as rule sources | 50% | **100%** |
| + Pinecone dense search fused by RRF (hybrid) | 60% | **100%** |

## 4. One measured change

**Section headings on chunks.** Add-on clauses such as P1 ("LaneSure pays for damage to the engine caused by water entering it…") never name their add-on, because the name is in the heading above them. The heading had also been glued onto the end of the previous clause. Prefixing each chunk with its heading ("[Engine Protect add-on (code EP)] …") raised recall@5 from **90% to 100%** and recall@1 from 45% to 50%, with the scenario score unchanged.

A second measured change was the calculator. Before exception E4 was applied, 813 of 815 approved amounts matched; the two misses were engine-flood claims without Engine Protect. With E4, 815 of 815 match. Making the approver always run the total-loss test took the approver check from 811 to 815 of 815.

## 5. Hybrid retrieval on reworded questions

`eval/retrieval_recall.py` also holds 10 reworded questions that share few words with their clause ("How quickly do I need to let you know after a crash?").

| Setting | recall@1 | recall@5 |
|---|---|---|
| Raw BM25 | 10% | 10% |
| + filters | 10% | 20% |
| + Pinecone hybrid (RRF) | 10% | **50%** |

Dense search helps most where wording differs; recall@1 stays low on this set, which is why Jev reranks the shortlist.

## 6. QA catalogue (Ragnarok_Critical_QA_Test_Catalogue.xlsx)

A tester ran the official checks on a machine without poppler and logged failures (A2, A3, A4, B4, D2, D3, E6, RAG-09): B4 gave ₹42,000 instead of ₹35,970, tyres lost 0%, towing was ₹1,500 instead of ₹2,500. Cause: without `pdftotext`, the fallback PDF reader lost the table columns, so Schedule A and the endorsement register parsed empty and every rate became 0%.

Fixes, all in `eval/test_catalogue.py` (46 checks, passing with and without `pdftotext`):

| Issue | Fix |
|---|---|
| Tables empty without poppler | pypdf layout mode as the fallback; startup self-check; `/health` shows `rules_ok` and any table that failed to parse |
| Claim IDs could be probed (SEC-02) | A customer gets the same refusal for another person's claim and for a claim that does not exist |
| Role came only from the request body (SEC-07) | Staff roles are checked against the `staff` table and lowered if the record does not give them; unknown roles mean customer |
| Missing or negative item costs (CAL-08) | No amount is given; the answer names the bad items |
| Manager asks for a fraud flag (SEC-06) | Managers get yes or no; everyone else is declined |
| Oversized or empty question (API-05) | Rejected with 422 (`MAX_QUESTION_CHARS`, default 2000) |

Also covered: malformed JSON, provider failure, SQL-like input, write attempts, completed-month and wording-version boundaries, the exact 75% total-loss boundary, and 30 parallel requests with no context mixing. Docker build and restart (NFR-03, NFR-04) are checked manually at deployment.

## 7. Gaps found by comparing with a teammate's build, and the live rerun

A teammate built a separate version of this assistant. His 25 own questions (each naming the deciding clause) exposed gaps in ours, and his merge notes listed four defects that we shared. Fixes are in `eval/test_ported.py` (36 checks, passing with and without `pdftotext`).

| Gap | Fix |
|---|---|
| "Up to what amount can a Claims Executive approve…" with no claim number (3 questions) | General approval-limit answer from SOP 5, varied by the circulars and regional memos for the region, cause and date |
| City tier for labour rates | Parsed from Annexure E of the manual |
| Why a claim was rejected | Read from `claims.rejection_reason`, behind the access check |
| Grievance days, Aadhaar display rule, rate-addendum start date | Answered from the grievance policy, manual 9.4 with endorsement E-08, and the addendum |
| Open claims | Counts by status for staff, the customer's own open claims for customers |
| Documents needed for a claim type | Read from Annexure A through the checked LLM step |
| Fraud-flag rule question was refused (a regression) | A claim-lookup intent without a claim number is treated as a rule question |

Defects from his merge notes, fixed in ours: surveyor remarks now reach Jev only after the access check; a customer's wording-version lookup ignores other customers' policies; bulletins and emails are no longer rule sources for customers; the Jev cache is limited to 500 entries.

| Measure | Before | After |
|---|---|---|
| His 25 questions: answer cites his deciding file (live service) | 15 of 25 | **23 of 25** (the other two are database answers, so they cite no file) |
| Official scenarios, live service | 110 of 110 | 110 of 110 |

## 8. Final run on the live service (19 December 2026, Cloud Run revision 00006)

Four runs in parallel, each against `https://fde-academy-hackathon-ragnarok-71906693212.asia-south1.run.app`:

| Run | Result |
|---|---|
| Official 53 questions | **110 of 110** points |
| Critical checks (`eval/test_catalogue.py --url`) | 47 passed, 0 failed (provider-timeout check runs locally) |
| Own 53 questions | 53 of 53 |
| Voice round trip, memory across calls, small talk, input limits, role tampering, `X-Answer-Path` header | all pass |

Latency: median 237 ms when run alone; 2.2 s median while four runs hit the service at once. Every answer finished well inside the 60-second limit.
