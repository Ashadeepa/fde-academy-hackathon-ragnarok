# Evaluation

All numbers were measured on 18 December 2026 with the keyword fallback (no `TYPESAFE_API_KEY` on the build machine). The Jev request bodies were validated against TypeSafe's OpenAPI schema, and every Jev code path was exercised with a simulated Jev. Rerun the Jev numbers with a key: `python eval/retrieval_recall.py` adds a "Jev rerank" row automatically.

## 1. Scenario points

`python tools/runner.py --url http://127.0.0.1:8000/ask ... && python tools/score.py --scorecard SCORECARD.md`

**103 of 110 checked points** (Level 1: 7 of 7, Level 2: 28 of 28, Level 3: 48 of 51, Level 4: 20 of 24), plus D9 voice in the video. Median answer time: 1 ms.

| Missed | Why | Fix |
|---|---|---|
| E5 complaint on a recorded call | The helpline WAV is not transcribed on the build machine (no Whisper locally), so the assistant says it cannot find the call date instead of guessing | Set `GROQ_API_KEY`; the recording is transcribed once at startup and cached by hash |
| E7a SIU recommendation (manager) | The SIU file is password-protected | Set `SIU_PDF_PASSWORD` on the server. E7b (executive) is already declined correctly |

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
| + Jev Noul rerank | run with a key | run with a key |

## 4. One measured change

**Section headings on chunks.** Add-on clauses such as P1 ("LaneSure pays for damage to the engine caused by water entering it…") never name their add-on, because the name is in the heading above them. The heading had also been glued onto the end of the previous clause. Prefixing each chunk with its heading ("[Engine Protect add-on (code EP)] …") raised recall@5 from **90% to 100%** and recall@1 from 45% to 50%, with the scenario score unchanged.

A second measured change was the calculator. Before exception E4 was applied, 813 of 815 approved amounts matched; the two misses were engine-flood claims without Engine Protect. With E4, 815 of 815 match. Making the approver always run the total-loss test took the approver check from 811 to 815 of 815.
