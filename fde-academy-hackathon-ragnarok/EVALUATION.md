# Evaluation

## Scorecard

[Your points by level from SCORECARD.md, and which scenarios still fail, and why.]

## Retrieval

[How you measured retrieval, separately from the final answers. At least:
- a retrieval test set: questions from `eval/`, each with the file and clause that decide it
- the share of those questions whose deciding clause is in your top 5 results (recall at 5), and in your top 1
- the same numbers broken down by kind of source: text PDF, scan, image, audio, spreadsheet, Word
- one retrieval change you measured, such as adding embeddings, a reranker, metadata filters or cross-reference following, with the numbers before and after]

### Recall@5 log

Questions: our own set in `eval/questions.jsonl`, each naming the chunks (source file and locator) that decide it. A question is found when any of them is in the top 5 hits. Run: `.venv/bin/python eval/recall.py`. One row per change; earlier rows are never edited.

| Date | Questions | Recall@5 | Retrieval settings | Missed |
|---|---|---|---|---|
| 2026-12-19 | 26 | 0.92 | BM25, default in_force filter, no reranker (baseline) | R08, R11 |
| 2026-12-19 | 26 | 0.92 | Same settings, after scan and image ingest code (Task 10). Vision cache still empty: the live pass hit the OpenRouter free daily limit, so no scan chunks yet | R08, R11 |

## Your own tests

[How many questions you added in `eval/`, why you chose them, and the one command that runs them.]

## One improvement you measured

| What you changed | Points before | Points after | Kept? |
|---|---|---|---|
| | | | |

## Anything else you measured (optional)

[Answer time, cost per answer, OCR accuracy, or a RAGAS, DeepEval or promptfoo run.]
