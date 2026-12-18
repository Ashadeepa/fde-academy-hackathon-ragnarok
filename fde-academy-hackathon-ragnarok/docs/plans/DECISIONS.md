# Decision records

## 2026-12-19: Search reranker is an LLM rerank through the model chain, with BM25 order as the fallback

- **Decision (owner-approved):** BM25 picks up to 12 in-force candidates (`app/search.py`). The same free model chain that writes answers (`LLM_CHAIN`, Groq first, then OpenRouter) is asked once per question to order them; the top 4 become the answer context. The reranker is `answer.llm_reranker`, passed to `search(..., rerank=...)`. It sees the question and a masked 500-character excerpt of each candidate, and replies with a list of candidate numbers.
- **Why:** plain BM25 ranks the deciding clause low on many questions (Task 6 measured rough recall 0.42 to 0.63; the first policy-wording hit for the reporting-deadline question sits at rank 3). A model reading the candidates can tell a wording clause from an FAQ paraphrase. No embedding model or extra service is needed.
- **Fallback:** when no model answers (no key, network error, timeout, an unreadable reply or an invalid order), the BM25 order stands. Search never fails because of the reranker, and the reranker gets a copy of the candidate list, so it cannot change it.
- **Cost if wrong:** one extra model call per question (latency, and free-tier quota shared with the answer call; each call is capped by a 45-second per-question budget). A poor rerank can push the deciding clause out of the top 4, which shows as a lower recall@5 in Task 9. If that happens, the remedies are smaller chunks or a longer excerpt per candidate, not a new retriever.
