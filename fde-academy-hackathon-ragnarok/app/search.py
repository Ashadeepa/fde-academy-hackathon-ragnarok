"""BM25 search over chunks, filtered by metadata, with an optional reranker.

A reranker is a callable rerank(query, candidates) -> list[int] | None that returns positions in
candidates, best first. When none is given, it returns None, raises, or returns anything that is not
a list of valid positions, the BM25 order stands. The LLM reranker is passed in by the caller.
"""
import re
from collections.abc import Callable
from dataclasses import dataclass

from rank_bm25 import BM25Okapi

from ingest import Chunk

Reranker = Callable[[str, list[Chunk]], list[int] | None]

RERANK_POOL = 12  # BM25 candidates handed to the reranker


def in_force(meta: dict) -> bool:
    """The default filter: archived and draft documents are never answer context."""
    return meta.get("status") not in ("archive", "draft")


@dataclass
class Index:
    chunks: list[Chunk]
    bm25: BM25Okapi


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def build_index(chunks: list[Chunk]) -> Index:
    return Index(list(chunks), BM25Okapi([tokens(c.text) for c in chunks]))


def search(index: Index, query: str, meta_filter: Callable[[dict], bool] = in_force, k: int = 4,
           rerank: Reranker | None = None, allow: Callable[[Chunk], bool] | None = None) -> list[Chunk]:
    """allow, when given, is a second filter on the whole chunk, such as the asker's role scope."""
    scores = index.bm25.get_scores(tokens(query))
    ranked = sorted(
        (i for i, c in enumerate(index.chunks)
         if scores[i] > 0 and meta_filter(c.meta) and (allow is None or allow(c))),
        key=lambda i: -scores[i],
    )
    candidates = [index.chunks[i] for i in ranked[:max(k, RERANK_POOL)]]
    if rerank is not None:
        candidates = _reorder(candidates, _ask(rerank, query, candidates))
    return candidates[:k]


def _ask(rerank: Reranker, query: str, candidates: list[Chunk]) -> list[int] | None:
    try:
        return rerank(query, list(candidates))  # a copy, so the reranker cannot change the candidates
    except Exception:  # any reranker failure falls back to BM25 order
        return None


def _reorder(candidates: list[Chunk], order) -> list[Chunk]:
    """Candidates in the reranker's order, then any it left out in BM25 order."""
    valid = isinstance(order, list) and all(
        isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(candidates) for i in order
    )
    if not valid:
        return candidates
    first = list(dict.fromkeys(order))
    return [candidates[i] for i in first] + [c for i, c in enumerate(candidates) if i not in first]
