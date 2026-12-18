"""Rebuild app/cache/chunks.json and app/cache/ingest_report.json from the data room.

Run from the kit folder: .venv/bin/python tools/build_cache.py
The whole cache is rebuilt each time. Both files are committed, so the service never re-reads the
data room at startup. Files in _archive/ are cached and tagged "archive", never dropped here.
"""
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import config  # noqa: E402
from ingest import text  # noqa: E402


def main() -> None:
    settings = config.load()
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    text.REPORT_PATH.unlink(missing_ok=True)

    files = sorted(p for p in (settings.data_dir / "documents").rglob("*") if p.is_file() and not p.name.startswith("."))
    chunks = [c for path in files for c in text.load_text(path)]

    out = settings.cache_dir / "chunks.json"
    out.write_text(json.dumps([asdict(c) for c in chunks], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if not text.REPORT_PATH.exists():
        text.REPORT_PATH.write_text("[]\n", encoding="utf-8")
    print(f"{len(chunks)} chunks from {len(files)} files -> {out}")
    print(f"ingest report -> {text.REPORT_PATH}")


if __name__ == "__main__":
    main()
