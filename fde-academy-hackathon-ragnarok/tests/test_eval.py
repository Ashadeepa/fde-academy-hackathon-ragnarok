import sys

from conftest import KIT, load_all_text_chunks, load_eval_questions
from ingest import Chunk
from search import build_index, in_force

sys.path.insert(0, str(KIT / "eval"))  # eval/recall.py is a script, not a package
from recall import recall_at_5  # noqa: E402


def test_recall_is_a_fraction():
    r = recall_at_5(load_eval_questions(), build_index(load_all_text_chunks()))
    assert 0.0 <= r <= 1.0


def test_every_deciding_clause_is_an_in_force_chunk():
    chunks = {(c.source, c.locator): c for c in load_all_text_chunks()}
    questions = load_eval_questions()
    assert len(questions) >= 15
    assert len({q["id"] for q in questions}) == len(questions)
    for q in questions:
        assert q["deciding"], q["id"]
        for d in q["deciding"]:
            chunk = chunks.get((d["source"], d["locator"]))
            assert chunk is not None, (q["id"], d)
            assert in_force(chunk.meta), (q["id"], d)


def test_questions_cover_scans_tables_pdf_docx_and_csv():
    sources = {d["source"] for q in load_eval_questions() for d in q["deciding"]}
    assert any("scanned" in s for s in sources)
    for ext in (".pdf", ".docx", ".csv"):
        assert any(s.endswith(ext) for s in sources), ext


def test_no_question_names_the_withdrawn_circular():
    text = (KIT / "eval" / "questions.jsonl").read_text(encoding="utf-8")
    assert "MC-2026/09" not in text


def _toy(n: int) -> list[Chunk]:
    """n chunks that match "towing", the first scoring highest, and twice as many that do not (so the
    term is in under half the chunks and keeps a positive BM25 weight)."""
    hits = [Chunk(f"{i}.md", "para 1", "towing " * (n - i) + "filler words", {"status": "in_force"})
            for i in range(n)]
    misses = [Chunk(f"glass{i}.md", "para 1", "glass damage filler words", {"status": "in_force"})
              for i in range(2 * n)]
    return hits + misses


def test_found_only_when_a_deciding_clause_is_in_the_top_5():
    idx = build_index(_toy(8))
    q = lambda *srcs: {"id": "x", "question": "towing", "deciding": [{"source": s, "locator": "para 1"} for s in srcs]}
    assert recall_at_5([q("4.md")], idx) == 1.0  # rank 5
    assert recall_at_5([q("5.md")], idx) == 0.0  # rank 6
    assert recall_at_5([q("7.md", "0.md")], idx) == 1.0  # any deciding clause is enough
    assert recall_at_5([q("0.md"), q("6.md")], idx) == 0.5
