"""Shared data structures for the PDF narrator."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal


@dataclass(frozen=True)
class Highlight:
    """A rectangular area to highlight on one PDF page.

    ``rect`` is stored as ``(x0, y0, x1, y1)``.  When ``normalized`` is true the
    values are fractions of the page width/height; otherwise they are PDF
    points.  For ``kind == "text"`` the rectangle is found by searching the page
    text.  For ``kind == "page"`` the whole page is treated as the target.
    """

    kind: Literal["text", "rect", "page"]
    rect: tuple[float, float, float, float] | None = None
    text: str | None = None
    normalized: bool = True


@dataclass(frozen=True)
class SpeechSegment:
    """A piece of narration plus the pause that follows it."""

    text: str
    pause_after: float = 0.0


@dataclass
class Cue:
    """One timestamped narration cue."""

    number: int
    start_seconds: float
    page: int  # 1-based page number as written by the user
    narration: str
    segments: list[SpeechSegment]
    highlight: Highlight | None
    tag: str | None = None
    post_pause: float = 0.0
    source_line: int = 0

    @property
    def timestamp_label(self) -> str:
        return format_timestamp(self.start_seconds)


@dataclass
class Script:
    cues: list[Cue] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass
class SpeechAsset:
    """A generated audio file for one speech segment."""

    path: str


def format_timestamp(seconds: float) -> str:
    seconds = max(0.0, seconds)
    total = int(round(seconds))
    hours, remainder = divmod(total, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours:d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"
