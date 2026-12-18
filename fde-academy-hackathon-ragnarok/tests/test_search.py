from conftest import load_all_text_chunks
from ingest import Chunk
from search import build_index, search


def test_search_returns_clause_for_reporting_deadline():
    idx = build_index(load_all_text_chunks())
    hits = search(idx, "how soon after a loss must an own-damage claim be intimated", lambda m: m["status"] != "archived")
    assert any("Policy_Wording" in c.source for c in hits[:4])


def _chunk(source: str, text: str, status: str = "in_force") -> Chunk:  # M2: the status taxonomy (search.STATUSES)
    return Chunk(source, "para 1", text, {"status": status})


TOY = [
    _chunk("a.md", "towing charges are paid up to a limit"),
    _chunk("b.md", "towing towing charges for a breakdown"),
    _chunk("c.md", "towing rule from an old circular", status="archived"),
    _chunk("d.md", "towing rule in a proposed circular", status="draft"),
    _chunk("e.md", "glass damage is covered"),
    _chunk("f.md", "fire and theft are covered"),
]


def test_default_filter_excludes_archive_and_draft():
    hits = search(build_index(TOY), "towing rule")
    assert {c.source for c in hits} == {"a.md", "b.md"}


def test_meta_filter_can_admit_archive():
    hits = search(build_index(TOY), "towing rule", lambda m: True)
    assert {"c.md", "d.md"} <= {c.source for c in hits}


def test_chunks_sharing_no_query_term_are_not_returned():
    hits = search(build_index(TOY), "towing")
    assert "e.md" not in {c.source for c in hits}


def test_reranker_order_is_used():
    idx = build_index(TOY)
    bm25 = [c.source for c in search(idx, "towing charges")]
    reranked = [c.source for c in search(idx, "towing charges", rerank=lambda q, cands: [1, 0])]
    assert reranked == [bm25[1], bm25[0]]


def test_bm25_order_when_reranker_returns_none_or_fails():
    idx = build_index(TOY)
    bm25 = [c.source for c in search(idx, "towing charges")]

    def broken(q, cands):
        raise RuntimeError("no model answered")

    for rerank in (lambda q, cands: None, broken, lambda q, cands: [7, 0], lambda q, cands: ["x"]):
        assert [c.source for c in search(idx, "towing charges", rerank=rerank)] == bm25


def test_k_limits_the_hits():
    assert len(search(build_index(TOY), "towing charges covered", k=2)) == 2


def test_reranker_gets_a_copy_of_the_candidates():
    idx = build_index(TOY)
    bm25 = [c.source for c in search(idx, "towing charges")]

    def greedy(q, cands):
        cands.clear()  # a reranker that changes its input must not change the result
        return None

    assert [c.source for c in search(idx, "towing charges", rerank=greedy)] == bm25


def test_allow_filter_drops_chunks():
    hits = search(build_index(TOY), "towing charges", allow=lambda c: c.source != "a.md")
    assert "a.md" not in {c.source for c in hits} and "b.md" in {c.source for c in hits}
