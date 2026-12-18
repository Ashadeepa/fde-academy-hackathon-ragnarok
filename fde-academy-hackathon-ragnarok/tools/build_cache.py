"""Rebuild app/cache/chunks.json and app/cache/ingest_report.json from the data room.

Run from the kit folder: .venv/bin/python tools/build_cache.py
The whole cache is rebuilt each time. Both files are committed, so the service never re-reads the
data room at startup. Files in _archive/ are cached and tagged "archived" (or "draft"), never dropped here;
every chunk carries a status from search.STATUSES and the in-force search filters on it.
Chunks are clause-level for wordings, the manual, the add-on wording, guidelines and the SOP, and one per
group of rows for every sheet of the spreadsheets (see ingest/text.py).
Every chunk's text goes through access.mask_all before it is written: a phone number keeps only its last four
digits, also one that a source had already masked in part (such as "+91 ••••• 41692").
Scans, images and audio are read first from app/cache/media_cache.json, the verified transcripts of the
Ashadeepa/fde-academy-hackathon-ragnarok team, used only when the file's SHA-256 matches the entry; no model is
called for those files, and a file whose hash does not match is reported "unreadable" (hash mismatch).
Any other scan or image is read through app/cache/vision.json; the vision model is asked only for a file
that is not in it yet, and only when OPENROUTER_API_KEY is set (in app/.env).
Any other audio is transcribed through app/cache/audio.json the same way, by Groq Whisper with GROQ_API_KEY.
"""
import json
import sys
from dataclasses import asdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import access  # noqa: E402
import config  # noqa: E402
from ingest import Chunk, audio, images, text  # noqa: E402


def chunks_for(path: Path) -> list[Chunk]:
    """Every chunk of one file. An image file goes to vision only. For a PDF, a page's vision reading
    replaces every text-layer chunk of that page (a scan with a hidden OCR layer)."""
    if path.suffix.lower() in audio.AUDIO_TYPES:
        return audio.load_audio(path)
    if path.suffix.lower() in images.IMAGE_TYPES:
        return images.load_scan(path)
    found, _ = images.verified_entry(path) if path.suffix.lower() == ".pdf" else (None, None)
    if found == images.HASH_MISMATCH:
        return images.load_scan(path)  # one unreadable chunk; its own text or OCR layer is never read
    if found == images.VERIFIED:
        # the verified transcript, plus any page that shows a visible text layer; a hidden OCR layer is dropped
        visible = images.visible_text_pages(path)
        from_text = [c for c in text.load_text(path) if _page(c) in visible] if visible else []
        return from_text + images.load_scan(path)
    from_text = text.load_text(path)
    if path.suffix.lower() != ".pdf":
        return from_text
    from_vision = images.load_scan(path)
    replaced = {c.locator for c in from_vision}
    return [c for c in from_text if _page(c) not in replaced] + from_vision


def _page(chunk: Chunk) -> str:
    """The "page N" a text chunk was read from; a clause chunk keeps its page in meta.page."""
    page = chunk.meta.get("page")
    return f"page {page}" if page else chunk.locator


def main() -> None:
    settings = config.load()
    settings.cache_dir.mkdir(parents=True, exist_ok=True)
    text.REPORT_PATH.unlink(missing_ok=True)

    files = sorted(p for p in (settings.data_dir / "documents").rglob("*") if p.is_file() and not p.name.startswith("."))
    chunks = [c for path in files for c in chunks_for(path)]
    text.apply_withdrawals(chunks)
    for chunk in chunks:
        chunk.text = access.mask_all(chunk.text)

    out = settings.cache_dir / "chunks.json"
    out.write_text(json.dumps([asdict(c) for c in chunks], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    if not text.REPORT_PATH.exists():
        text.REPORT_PATH.write_text("[]\n", encoding="utf-8")
    print(f"{len(chunks)} chunks from {len(files)} files -> {out}")
    print(f"ingest report -> {text.REPORT_PATH}")


if __name__ == "__main__":
    main()
