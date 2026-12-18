"""Rebuild app/cache/chunks.json and app/cache/ingest_report.json from the data room.

Run from the kit folder: .venv/bin/python tools/build_cache.py
The whole cache is rebuilt each time. Both files are committed, so the service never re-reads the
data room at startup. Files in _archive/ are cached and tagged "archive", never dropped here.
Scans and images are read through app/cache/vision.json; the vision model is asked only for a file
that is not in it yet, and only when OPENROUTER_API_KEY is set (in app/.env).
Audio is transcribed through app/cache/audio.json the same way, by Groq Whisper with GROQ_API_KEY.
"""
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import config  # noqa: E402
from ingest import Chunk, audio, images, text  # noqa: E402


def chunks_for(path: Path) -> list[Chunk]:
    """Every chunk of one file. An image file goes to vision only. For a PDF, a page's vision reading
    replaces its text-layer chunk when both have the same locator (a scan with a hidden OCR layer)."""
    if path.suffix.lower() in audio.AUDIO_TYPES:
        return audio.load_audio(path)
    if path.suffix.lower() in images.IMAGE_TYPES:
        return images.load_scan(path)
    from_text = text.load_text(path)
    if path.suffix.lower() != ".pdf":
        return from_text
    from_vision = images.load_scan(path)
    replaced = {c.locator for c in from_vision}
    return [c for c in from_text if c.locator not in replaced] + from_vision


def main() -> None:
    settings = config.load()
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    text.REPORT_PATH.unlink(missing_ok=True)

    files = sorted(p for p in (settings.data_dir / "documents").rglob("*") if p.is_file() and not p.name.startswith("."))
    chunks = [c for path in files for c in chunks_for(path)]
    text.apply_withdrawals(chunks)

    out = settings.cache_dir / "chunks.json"
    out.write_text(json.dumps([asdict(c) for c in chunks], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if not text.REPORT_PATH.exists():
        text.REPORT_PATH.write_text("[]\n", encoding="utf-8")
    print(f"{len(chunks)} chunks from {len(files)} files -> {out}")
    print(f"ingest report -> {text.REPORT_PATH}")


if __name__ == "__main__":
    main()
