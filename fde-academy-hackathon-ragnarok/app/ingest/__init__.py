"""Document ingest. Each loader turns one data-room file into chunks with metadata."""
from dataclasses import dataclass, field


@dataclass
class Chunk:
    source: str   # bare file name, as the scorer matches it
    locator: str  # "page 3", "para 12" or "row 7"
    text: str
    meta: dict = field(default_factory=dict)
