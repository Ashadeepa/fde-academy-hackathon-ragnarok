"""Pinecone dense search over the rule-source chunks, fused with BM25 in search.search (hybrid retrieval).

Ported from the Ashadeepa fork's app/vectors.py, with these changes:
  - the index input is only what may be a rule source: in force, not a record (no claim files, approval emails,
    IT export rows, helpline transcripts, SIU file), and no file that access.INTERNAL_RECORDS names. The fork
    indexed every chunk; this is the smaller of the two sets (owner ruling 3);
  - every hit is filtered again in search.search: rule_source, then the asker's customer filter
    (access.customer_may_read), before it is used;
  - Pinecone is asked only by answer.respond, after the guard, the access check and the handlers;
  - errors are recorded by type only; the key is never logged.

One serverless index with integrated embedding: plain text is upserted and Pinecone embeds it. The namespace is a
hash of the indexed set, so a changed data room is indexed afresh and an unchanged one is reused. Indexing runs in a
background thread at startup; until it finishes, search returns [] and retrieval is BM25 only.
"""
from __future__ import annotations

import hashlib
import logging
import os
import threading
import time

import access
from ingest import Chunk
from search import rule_source

log = logging.getLogger(__name__)

KEY_ENV = "PINECONE_API_KEY"
FIELD = "chunk_text"
BATCH = 90
TEXT_CHARS = 8000


def enabled() -> bool:
    return bool(os.environ.get(KEY_ENV, "").strip())


def index_name() -> str:
    return os.environ.get("PINECONE_INDEX", "lanesure-clauses")


def may_index(chunk: Chunk) -> bool:
    """A chunk Pinecone may hold: a rule source, and not from a file that is an internal record."""
    return rule_source(chunk.meta) and not any(name in chunk.source for name in access.INTERNAL_RECORDS)


def documents(chunks: list[Chunk]) -> list[dict]:
    """The index input: one document per indexable chunk, keyed by its position in chunks."""
    return [{"_id": f"c{i}", FIELD: f"{c.locator}: {c.text}"[:TEXT_CHARS], "pos": i, "file": c.source,
             "locator": c.locator, "doc_type": str(c.meta.get("doc_type") or "")}
            for i, c in enumerate(chunks) if may_index(c)]


class VectorSearch:
    def __init__(self, chunks: list[Chunk], start: bool = True):
        self.documents = documents(chunks)
        self.ready = False
        self.error: str | None = None
        self.index = None
        h = hashlib.sha256()
        for d in self.documents:
            h.update(f"{d['file']}|{d['locator']}|{d[FIELD]}".encode("utf-8"))
        self.namespace = "lanesure-" + h.hexdigest()[:16]
        self.thread: threading.Thread | None = None
        if start and enabled():
            self.thread = threading.Thread(target=self._build, daemon=True)
            self.thread.start()

    def status(self) -> dict:
        return {"enabled": enabled(), "ready": self.ready, "index": index_name(), "namespace": self.namespace,
                "documents": len(self.documents), "error": self.error}

    def _build(self) -> None:
        try:
            from pinecone import Pinecone, SchemaBuilder

            pc = Pinecone(api_key=os.environ[KEY_ENV])
            name = index_name()
            if not pc.indexes.exists(name=name):
                schema = SchemaBuilder().add_string_field(FIELD, full_text_search={"language": "en"}, embed={}).build()
                pc.indexes.create(name=name, schema=schema)
            while not pc.indexes.describe(name=name).status.ready:
                time.sleep(2)
            self.index = pc.index(name=name)
            if not self._filled():
                for i in range(0, len(self.documents), BATCH):
                    self.index.documents.upsert(namespace=self.namespace, documents=self.documents[i:i + BATCH])
                for _ in range(30):  # indexing is asynchronous
                    time.sleep(2)
                    if self._filled():
                        break
            self.ready = True
            log.info("pinecone: ready, namespace %s, %d documents", self.namespace, len(self.documents))
        except Exception as e:
            self.error = type(e).__name__
            log.warning("pinecone: not ready (%s); retrieval is BM25 only", self.error)

    def _filled(self) -> bool:
        try:
            r = self.index.documents.search(namespace=self.namespace, top_k=1, include_fields=["pos"],
                                            score_by=[{"type": "embed", "fields": [FIELD], "query": "claim"}])
            return bool(r.matches)
        except Exception:
            return False

    def search(self, query: str, top_k: int = 30) -> list[int]:
        """Positions in the chunk list, best first; [] until the index is ready or on any error."""
        if not self.ready or self.index is None:
            return []
        try:
            r = self.index.documents.search(namespace=self.namespace, top_k=top_k, include_fields=["pos"],
                                            score_by=[{"type": "embed", "fields": [FIELD], "query": query}])
            return [p for p in (_position(m) for m in r.matches) if p is not None]
        except Exception as e:
            self.error = f"search {type(e).__name__}"
            return []


def _position(match) -> int | None:
    pos = getattr(match, "pos", None)
    if pos is None:
        fields = getattr(match, "fields", None)
        if isinstance(fields, dict):
            pos = fields.get("pos")
    if pos is None:
        ident = str(getattr(match, "id", None) or getattr(match, "_id", None) or "")
        pos = ident[1:] if ident.startswith("c") else None
    try:
        return int(pos)
    except (TypeError, ValueError):
        return None
