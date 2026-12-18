"""Pinecone vector search over the clause chunks, fused with local BM25 (hybrid retrieval).

- One serverless index with integrated embedding (llama-text-embed-v2): we upsert plain text, Pinecone embeds it.
- The namespace is a hash of the chunk set, so a changed data room gets its own namespace and is indexed afresh;
  an unchanged one is reused across restarts and instances (no re-embedding).
- Indexing runs in a background thread at startup; until it finishes, retrieval is BM25 only.
- Without PINECONE_API_KEY, or on any Pinecone error, retrieval stays BM25 only.
"""
from __future__ import annotations

import hashlib
import os
import threading
import time

INDEX = os.environ.get("PINECONE_INDEX", "lanesure-clauses")
FIELD = "chunk_text"


class VectorSearch:
    def __init__(self, chunks: list[dict]):
        self.chunks = chunks
        self.ready = False
        self.error = None
        self.index = None
        h = hashlib.sha256()
        for c in chunks:
            h.update((c["file"] + "|" + c["locator"] + "|" + c["text"]).encode())
        self.namespace = "lanesure-" + h.hexdigest()[:16]
        if os.environ.get("PINECONE_API_KEY"):
            threading.Thread(target=self._build, daemon=True).start()

    def status(self) -> dict:
        return {"enabled": bool(os.environ.get("PINECONE_API_KEY")), "ready": self.ready, "index": INDEX,
                "namespace": self.namespace, "error": self.error}

    def _build(self):
        try:
            from pinecone import Pinecone, SchemaBuilder
            pc = Pinecone(api_key=os.environ["PINECONE_API_KEY"])
            if not pc.indexes.exists(name=INDEX):
                schema = SchemaBuilder().add_string_field(FIELD, full_text_search={"language": "en"}, embed={}).build()
                pc.indexes.create(name=INDEX, schema=schema)
            while not pc.indexes.describe(name=INDEX).status.ready:
                time.sleep(2)
            self.index = pc.index(name=INDEX)
            if not self._namespace_filled():
                docs = [{"_id": f"c{i}", FIELD: f"{c['locator']}: {c['text']}"[:8000], "pos": i, "file": c["file"],
                         "locator": c["locator"], "status": c["status"], "doc_type": c["doc_type"],
                         "version": int(c.get("version") or 0)} for i, c in enumerate(self.chunks)]
                for i in range(0, len(docs), 90):
                    self.index.documents.upsert(namespace=self.namespace, documents=docs[i:i + 90])
                for _ in range(30):  # indexing is asynchronous
                    time.sleep(2)
                    if self._namespace_filled():
                        break
            self.ready = True
            print(f"pinecone: ready, namespace {self.namespace}")
        except Exception as e:
            self.error = f"{type(e).__name__}: {str(e)[:200]}"
            print(f"pinecone: disabled ({self.error})")

    def _namespace_filled(self) -> bool:
        try:
            r = self.index.documents.search(namespace=self.namespace, top_k=1,
                                            score_by=[{"type": "embed", "fields": [FIELD], "query": "claim"}], include_fields=["pos"])
            return bool(r.matches)
        except Exception:
            return False

    def search(self, q: str, top_k: int = 30) -> list[int]:
        """Positions in the chunk list, best first, among chunks in force (other filters are applied by the caller)."""
        if not self.ready:
            return []
        try:
            r = self.index.documents.search(namespace=self.namespace, top_k=top_k,
                                            score_by=[{"type": "embed", "fields": [FIELD], "query": q}],
                                            filter={"status": {"$eq": "in_force"}}, include_fields=["pos"])
            out = []
            for m in r.matches:
                pos = getattr(m, "pos", None)
                if pos is None and hasattr(m, "fields"):
                    pos = (m.fields or {}).get("pos")
                if pos is None:
                    pos = int(str(getattr(m, "id", getattr(m, "_id", "c-1")))[1:])
                out.append(int(pos))
            return out
        except Exception as e:
            self.error = f"search {type(e).__name__}: {str(e)[:150]}"
            return []
