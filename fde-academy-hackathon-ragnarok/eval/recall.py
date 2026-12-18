"""Retrieval recall@5 over our own questions in eval/questions.jsonl.

Each question names the chunks that decide it, by source file and locator. A question is found when any
of them is in the top 5 hits. Recall is measured on BM25 with the default in_force filter and no
reranker, the deterministic baseline, so no model is called. Run: python eval/recall.py
"""
import json
import sys
from pathlib import Path

KIT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(KIT / "app"))  # the app modules import each other as top-level modules

from ingest import Chunk  # noqa: E402
from search import Index, build_index, search  # noqa: E402

K = 5


def found(question: dict, index: Index) -> bool:
    top = {(c.source, c.locator) for c in search(index, question["question"], k=K)}
    return any((d["source"], d["locator"]) in top for d in question["deciding"])


def recall_at_5(questions: list[dict], index: Index) -> float:
    return sum(found(q, index) for q in questions) / len(questions)


def main() -> None:
    chunks = json.loads((KIT / "app" / "cache" / "chunks.json").read_text(encoding="utf-8"))
    index = build_index([Chunk(**c) for c in chunks])
    lines = (KIT / "eval" / "questions.jsonl").read_text(encoding="utf-8").splitlines()
    questions = [json.loads(line) for line in lines if line.strip()]
    missed = [q["id"] for q in questions if not found(q, index)]
    print(f"questions: {len(questions)}")
    print(f"recall@5: {recall_at_5(questions, index):.2f}")
    print(f"missed: {', '.join(missed) or 'none'}")


if __name__ == "__main__":
    main()
