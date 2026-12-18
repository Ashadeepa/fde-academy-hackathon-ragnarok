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
RRF_POOL = 60  # BM25 hits that take part in the fusion with vector hits
RRF_K = 60  # reciprocal rank fusion: each list votes 1 / (RRF_K + rank)


# The chunk statuses tools/build_cache.py writes (meta.status). Only in_force is answer context by default.
STATUSES = ("in_force", "summary", "archived", "draft", "other_insurer", "irrelevant", "proposed",
            "under_review", "unreadable", "restricted", "superseded")
# Records (meta.doc_type): what happened on a claim, never a source of LaneSure's rules.
RECORD_TYPES = frozenset({"email", "transcript", "IT export", "claim file", "SIU file", "audit report"})


def in_force(meta: dict) -> bool:
    """The default filter: only in-force chunks are answer context. Summaries (FAQ, brochure), archived,
    draft, proposed, under-review, superseded, other insurers', irrelevant, unreadable and restricted
    chunks never are."""
    return meta.get("status") == "in_force"


def is_record(meta: dict) -> bool:
    return meta.get("doc_type") in RECORD_TYPES


def rule_source(meta: dict) -> bool:
    """The filter for rule search: in force and not a record. It reads only the metadata, never the
    question, so no word in a question can bring a record back."""
    return in_force(meta) and not is_record(meta)


def wording_versions(chunks: list[Chunk]) -> dict[str, str]:
    """{wording version: effective date} of the in-force policy wordings, as their own headers state."""
    return {c.meta["wording_version"]: c.meta["effective_from"] for c in chunks
            if c.meta.get("doc_type") == "wording" and in_force(c.meta)
            and c.meta.get("wording_version") and c.meta.get("effective_from")}


def wording_version_for(start, versions: dict[str, str]) -> str | None:
    """The wording that governs a policy, by its start date (clause A2): the latest in-force wording whose
    effective date is on or before the start. None when the start is before every wording held."""
    start = str(start)[:10]
    held = sorted((eff, v) for v, eff in versions.items() if eff <= start)
    return held[-1][1] if held else None


@dataclass
class Index:
    chunks: list[Chunk]
    bm25: BM25Okapi


def tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower())


def build_index(chunks: list[Chunk]) -> Index:
    return Index(list(chunks), BM25Okapi([tokens(c.text) for c in chunks]))


def search(index: Index, query: str, meta_filter: Callable[[dict], bool] = in_force, k: int = 4,
           rerank: Reranker | None = None, allow: Callable[[Chunk], bool] | None = None,
           dense: list[int] | None = None) -> list[Chunk]:
    """allow, when given, is a second filter on the whole chunk, such as the asker's role scope.
    dense, when given, is a list of chunk positions from vector search (Pinecone), best first. Each is kept only when
    it is a rule source and passes meta_filter and allow, exactly as a BM25 hit must; the two lists are then fused
    by reciprocal rank fusion. With no usable dense hit the order is BM25's alone."""
    scores = index.bm25.get_scores(tokens(query))

    def usable(i: int) -> bool:
        c = index.chunks[i]
        return meta_filter(c.meta) and (allow is None or allow(c))
    ranked = sorted((i for i in range(len(index.chunks)) if scores[i] > 0 and usable(i)), key=lambda i: -scores[i])
    hits = [i for i in dict.fromkeys(dense or [])
            if isinstance(i, int) and not isinstance(i, bool) and 0 <= i < len(index.chunks)
            and rule_source(index.chunks[i].meta) and usable(i)]
    if hits:
        fused: dict[int, float] = {}
        for rank, i in enumerate(ranked[:RRF_POOL]):
            fused[i] = fused.get(i, 0.0) + 1 / (RRF_K + rank)
        for rank, i in enumerate(hits):
            fused[i] = fused.get(i, 0.0) + 1 / (RRF_K + rank)
        ranked = sorted(fused, key=lambda i: -fused[i])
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
