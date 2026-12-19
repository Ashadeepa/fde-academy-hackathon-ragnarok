# Evaluation

Numbers were measured on 18 to 19 December 2026. Retrieval and the own-question sets ran with the keyword fallback; the scenario score ran against the live server with Jev warm, Pinecone hybrid retrieval and LLM-written document answers.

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
