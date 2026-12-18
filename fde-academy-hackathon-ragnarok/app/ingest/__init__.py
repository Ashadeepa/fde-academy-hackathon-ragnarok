"""Document ingest. Each loader turns one data-room file into chunks with metadata."""
from dataclasses import dataclass, field


@dataclass
class Chunk:
    source: str   # bare file name, as the scorer matches it
    locator: str  # "page 2, clause F1", "page 5, section 7.3", "section 6", "sheet NCB, rows 2-6", "para 12", "row 7"
    text: str
    meta: dict = field(default_factory=dict)
