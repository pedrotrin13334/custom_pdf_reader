"""Parser for the small timestamped narration-script format.

Example::

    # Comments begin with '#'
    [00:00] [page 1] [text: "Our Solar System"] Welcome to this short tour.
    [00:08] [page 2] [rect: 0.08 0.40 0.92 0.75] This chart compares the planets.

A cue starts with a timestamp.  Every following line that does not start with a
new timestamp is appended to that cue's narration (blank lines create a short
paragraph pause).  Page numbers are inherited from one cue to the next.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .models import Cue, Highlight, Script, SpeechSegment

PARAGRAPH_PAUSE = 0.45

_NUMBER = r"[-+]?(?:\d+(?:\.\d*)?|\.\d+)"
_TIMESTAMP = r"(?:\d{1,3}:)?\d{1,2}:\d{2}(?:[.,]\d{1,3})?"
_ARROW = r"-{1,2}>|–|—|-"

_CUE_BRACKETED_RE = re.compile(
    rf"^\s*\[(?P<start>{_TIMESTAMP})\s*(?:(?:{_ARROW})\s*(?P<end>{_TIMESTAMP}))?\]\s*"
)
_CUE_BARE_RE = re.compile(
    rf"^\s*(?P<start>{_TIMESTAMP})(?:\s*(?:{_ARROW})\s*(?P<end>{_TIMESTAMP}))?(?=\s|$)\s*"
)
_PAUSE_MARKER_RE = re.compile(
    r"\{\s*(?:pause|break)\s*[:=]\s*(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>ms|s)?\s*\}",
    re.IGNORECASE,
)
_KNOWN_DIRECTIVE_RE = re.compile(
    r"^(?:page\b|p(?=\.?\s*\d)|text\b|rect\b|image\b|box\b|pause\b|hold\b|"
    r"tag\b|highlight\b|whole\b|none\b|clear\b)",
    re.IGNORECASE,
)
_DIRECTIVE_WORDS = (
    "page",
    "p",
    "text",
    "rect",
    "image",
    "box",
    "pause",
    "hold",
    "tag",
    "highlight",
    "whole",
    "none",
    "clear",
)


class ScriptError(ValueError):
    """An invalid narration script, with a helpful source line number."""

    def __init__(self, message: str, line: int | None = None):
        self.line = line
        self.message = message
        super().__init__(f"Line {line}: {message}" if line else message)


@dataclass
class _DirectiveResult:
    page: int | None = None
    highlight: Highlight | None = None
    tag: str | None = None
    post_pause: float | None = None


@dataclass
class _PendingCue:
    start_seconds: float
    source_line: int
    page: int | None = None
    highlight: Highlight | None = None
    tag: str | None = None
    post_pause: float = 0.0
    header_text: str = ""
    continuation: list[str] = field(default_factory=list)
    blank_pending: bool = False

    def add_continuation(self, text: str) -> None:
        if self.blank_pending and (self.header_text or self.continuation):
            self.continuation.append("")
        self.blank_pending = False
        self.continuation.append(text.strip())

    def combined_text(self) -> str:
        chunks: list[str] = []
        if self.header_text.strip():
            chunks.append(self.header_text.strip())
        for line in self.continuation:
            if not line:
                chunks.append("\n\n")
            else:
                chunks.append(line)
        # Join ordinary lines with a space, but preserve paragraph separators.
        out = ""
        for chunk in chunks:
            if chunk == "\n\n":
                out = out.rstrip() + "\n\n"
            elif out:
                if out.endswith("\n\n"):
                    out += chunk
                else:
                    out += " " + chunk
            else:
                out = chunk
        return out.strip()


def parse_script(text: str) -> Script:
    """Parse narration-script source text into a :class:`Script`."""

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    pending: _PendingCue | None = None
    cues: list[Cue] = []
    warnings: list[str] = []
    last_page: int | None = None

    def finish_current() -> None:
        nonlocal pending, last_page
        if pending is None:
            return
        if pending.page is None:
            if last_page is None:
                raise ScriptError(
                    "the first cue needs a page number, for example [page 1]",
                    pending.source_line,
                )
            pending.page = last_page
        if pending.page < 1:
            raise ScriptError("page numbers must be 1 or greater", pending.source_line)

        narration = pending.combined_text()
        if not narration:
            raise ScriptError("cue has no narration text", pending.source_line)
        segments = _build_segments(narration)
        if not segments:
            raise ScriptError("cue has no speakable narration text", pending.source_line)
        if cues and pending.start_seconds < cues[-1].start_seconds:
            raise ScriptError(
                f"timestamp {_format_raw_time(pending.start_seconds)} goes backwards "
                f"(previous cue starts at {_format_raw_time(cues[-1].start_seconds)})",
                pending.source_line,
            )

        cues.append(
            Cue(
                number=len(cues) + 1,
                start_seconds=pending.start_seconds,
                page=pending.page,
                narration=narration,
                segments=segments,
                highlight=pending.highlight,
                tag=pending.tag,
                post_pause=pending.post_pause,
                source_line=pending.source_line,
            )
        )
        last_page = pending.page
        pending = None

    for line_number, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            if pending is not None and not stripped:
                pending.blank_pending = True
            continue

        match = _match_cue_header(raw_line)
        if match is not None:
            finish_current()
            start_value, after_header = match
            try:
                start_seconds = _parse_timestamp(start_value)
            except ValueError as exc:
                raise ScriptError(str(exc), line_number) from exc

            pending = _PendingCue(
                start_seconds=start_seconds,
                source_line=line_number,
            )
            rest, directives = _parse_header_directives(after_header, line_number)
            if directives.page is not None:
                pending.page = directives.page
            if directives.highlight is not None:
                pending.highlight = directives.highlight
            if directives.tag is not None:
                pending.tag = directives.tag
            if directives.post_pause is not None:
                pending.post_pause = directives.post_pause
            pending.header_text = rest.strip()
            continue

        if pending is None:
            raise ScriptError(
                "narration found before the first timestamped cue", line_number
            )

        if _looks_like_bad_timestamp(stripped):
            raise ScriptError(
                "timestamp is malformed (use [MM:SS] or [HH:MM:SS])", line_number
            )

        # Anything else is a continuation of the current cue.  This is handy for
        # long narration paragraphs.
        pending.add_continuation(stripped)

    finish_current()
    if not cues:
        raise ScriptError("the script contains no timestamped cues")

    return Script(cues=cues, warnings=warnings)


def _match_cue_header(line: str) -> tuple[str, str] | None:
    match = _CUE_BRACKETED_RE.match(line)
    if match:
        return match.group("start"), line[match.end() :]
    match = _CUE_BARE_RE.match(line)
    if match:
        return match.group("start"), line[match.end() :]
    return None


def _parse_header_directives(
    rest: str, line_number: int
) -> tuple[str, _DirectiveResult]:
    result = _DirectiveResult()
    position = 0
    highlight_seen = False
    tag_seen = False

    while True:
        position = _skip_separators(rest, position)
        if position >= len(rest) or rest[position] != "[":
            break
        extracted = _scan_bracket(rest, position)
        if extracted is None:
            raise ScriptError("unclosed '[' directive", line_number)
        content, position = extracted
        try:
            directive = _parse_directive(content)
        except ScriptError as exc:
            raise ScriptError(exc.message, line_number) from exc
        if directive is None:
            # Not a recognized directive: this bracket is part of the
            # narration (rather than a silently ignored typo).
            position = position - len(content) - 2
            break
        if directive.page is not None:
            result.page = directive.page
        if directive.highlight is not None:
            if highlight_seen:
                raise ScriptError(
                    "only one highlight target may be used per cue",
                    line_number,
                )
            result.highlight = directive.highlight
            highlight_seen = True
        if directive.tag is not None:
            if tag_seen:
                raise ScriptError(
                    "only one tag may be used per cue",
                    line_number,
                )
            result.tag = directive.tag
            tag_seen = True
        if directive.post_pause is not None:
            result.post_pause = directive.post_pause

    narration = rest[position:].lstrip()
    while narration.startswith("|"):
        narration = narration[1:].lstrip()
    return narration, result


def _skip_separators(text: str, position: int) -> int:
    while position < len(text) and (text[position].isspace() or text[position] == "|"):
        position += 1
    return position


def _scan_bracket(text: str, position: int) -> tuple[str, int] | None:
    """Return the contents of a [..] group and the position after it."""

    if position >= len(text) or text[position] != "[":
        return None
    quote: str | None = None
    escaped = False
    for index in range(position + 1, len(text)):
        char = text[index]
        if escaped:
            escaped = False
            continue
        if char == "\\":
            escaped = True
            continue
        if quote:
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char
        elif char == "]":
            return text[position + 1 : index], index + 1
    return None


def _parse_directive(content: str) -> _DirectiveResult | None:
    raw = content.strip()
    if not raw:
        return None
    lowered = raw.lower()

    if not _KNOWN_DIRECTIVE_RE.match(raw):
        return None

    # Whole-page target.
    if re.fullmatch(r"whole\s+(?:page|slide)", raw, re.IGNORECASE):
        return _DirectiveResult(highlight=Highlight(kind="page"))
    if re.fullmatch(r"(?:highlight\s*[:=]\s*)?page(?:\s+target)?", raw, re.IGNORECASE):
        return _DirectiveResult(highlight=Highlight(kind="page"))
    if re.fullmatch(r"(?:none|clear)", raw, re.IGNORECASE):
        return _DirectiveResult()

    match = re.fullmatch(
        r"(?:page|p)\.?\s*(?:=|:)?\s*(?P<page>\d+)", raw, re.IGNORECASE
    )
    if match:
        page = int(match.group("page"))
        if page < 1:
            raise ScriptError("page numbers must be 1 or greater")
        return _DirectiveResult(page=page)

    match = re.fullmatch(
        r"(?:page|p)\.?\s*(?:=|:)?\s*(?P<page>\d+)\s+(?P<rest>.+)",
        raw,
        re.IGNORECASE,
    )
    if match:
        raise ScriptError("page directive must contain only a page number")

    # Named navigation marker: [tag: "Inner planets"].
    match = re.fullmatch(
        r"tag\s*(?::|=|\s)\s*(?P<value>.+)",
        raw,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        value = _unquote(match.group("value").strip())
        if not value:
            raise ScriptError("tag name is empty")
        return _DirectiveResult(tag=value)
    if re.fullmatch(r"tag", raw, re.IGNORECASE):
        raise ScriptError('tag needs a name, for example [tag: "Introduction"]')

    # Text search target: [text: "exact words on the page"].
    match = re.fullmatch(
        r"(?:highlight\s*[:=]\s*)?(?:text)\s*(?::|=|\s)\s*(?P<value>.+)",
        raw,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        match = re.fullmatch(
            r"highlight\s*[:=]\s*(?P<value>.+)", raw, re.IGNORECASE | re.DOTALL
        )
    if match:
        value = _unquote(match.group("value").strip())
        if not value:
            raise ScriptError("text highlight target is empty")
        return _DirectiveResult(highlight=Highlight(kind="text", text=value))

    # Rectangle: [rect: 10 20 80 60] percentages, or fractions 0 to 1.
    match = re.fullmatch(
        r"(?:highlight\s*[:=]\s*)?(?:rect|image)\s*(?::|=|\s)\s*(?P<values>.+)",
        raw,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        values = _parse_numbers(match.group("values"), count=4, label="rect")
        x0, y0, x1, y1 = values
        if any(value > 1.0 for value in values):
            if not all(0.0 <= value <= 100.0 for value in values):
                raise ScriptError(
                    "rect values must be percentages between 0 and 100 "
                    "(or fractions between 0 and 1)"
                )
            x0, y0, x1, y1 = (value / 100.0 for value in values)
        if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
            raise ScriptError(
                "rect values must satisfy left < right and top < bottom, "
                "using percentages 0 to 100 or fractions 0 to 1"
            )
        return _DirectiveResult(
            highlight=Highlight(kind="rect", rect=(x0, y0, x1, y1), normalized=True)
        )

    # PDF-point rectangle: [box: 72 100 540 300].
    match = re.fullmatch(
        r"(?:highlight\s*[:=]\s*)?box\s*(?::|=|\s)\s*(?P<values>.+)",
        raw,
        re.IGNORECASE | re.DOTALL,
    )
    if match:
        x0, y0, x1, y1 = _parse_numbers(match.group("values"), count=4, label="box")
        if not (0.0 <= x0 < x1 and 0.0 <= y0 < y1):
            raise ScriptError(
                "box values must satisfy 0 <= left < right and 0 <= top < bottom"
            )
        return _DirectiveResult(
            highlight=Highlight(kind="rect", rect=(x0, y0, x1, y1), normalized=False)
        )

    # Extra pause after this cue.
    match = re.fullmatch(
        r"(?:pause|hold)\s*(?::|=|\s)\s*(?P<value>\d+(?:\.\d+)?)\s*(?P<unit>ms|s)?",
        raw,
        re.IGNORECASE,
    )
    if match:
        return _DirectiveResult(post_pause=_duration(match))

    raise ScriptError(
        "unrecognized directive; use page, text, rect, image, box, tag, pause, "
        "whole page, or none"
    )


def _parse_numbers(value: str, count: int, label: str) -> tuple[float, ...]:
    if not re.fullmatch(rf"[\s,]*{_NUMBER}(?:[\s,]+{_NUMBER}){{3}}[\s,]*", value):
        raise ScriptError(f"{label} needs exactly four numbers")
    numbers = tuple(float(part) for part in re.findall(_NUMBER, value))
    if len(numbers) != count:
        raise ScriptError(f"{label} needs exactly four numbers")
    return numbers


def _duration(match: re.Match[str]) -> float:
    value = float(match.group("value"))
    unit = (match.group("unit") or "s").lower()
    if unit == "ms":
        value /= 1000.0
    return max(0.0, value)


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
        value = value[1:-1]
        value = value.replace('\\"', '"').replace("\\'", "'").replace("\\\\", "\\")
    return value.strip()


def _parse_timestamp(value: str) -> float:
    cleaned = value.strip().replace(",", ".")
    parts = cleaned.split(":")
    if len(parts) not in (2, 3):
        raise ValueError("invalid timestamp")
    try:
        numbers = [float(part) for part in parts]
    except ValueError as exc:
        raise ValueError("invalid timestamp") from exc
    if len(numbers) == 2:
        minutes, seconds = numbers
        hours = 0.0
    else:
        hours, minutes, seconds = numbers
    if seconds >= 60 or minutes >= 60 and len(numbers) == 3:
        raise ValueError("invalid timestamp: minutes and seconds must be below 60")
    return hours * 3600 + minutes * 60 + seconds


def _format_raw_time(seconds: float) -> str:
    minutes = int(seconds // 60)
    secs = seconds - minutes * 60
    return f"{minutes:02d}:{secs:06.3f}".rstrip("0").rstrip(".")


def _looks_like_bad_timestamp(stripped: str) -> bool:
    if not stripped.startswith("["):
        return False
    closing = stripped.find("]")
    if closing < 0:
        return False
    head = stripped[1:closing]
    return ":" in head and bool(re.search(r"\d", head))


def _build_segments(narration: str) -> list[SpeechSegment]:
    paragraphs = [part for part in re.split(r"\n{2,}", narration) if part.strip()]
    segments: list[SpeechSegment] = []
    for paragraph_index, paragraph in enumerate(paragraphs):
        paragraph_segments = _segments_with_explicit_pauses(paragraph)
        if paragraph_index < len(paragraphs) - 1 and paragraph_segments:
            last = paragraph_segments[-1]
            paragraph_segments[-1] = SpeechSegment(
                text=last.text,
                pause_after=max(last.pause_after, PARAGRAPH_PAUSE),
            )
        segments.extend(paragraph_segments)
    return [segment for segment in segments if segment.text.strip()]


def _segments_with_explicit_pauses(paragraph: str) -> list[SpeechSegment]:
    result: list[SpeechSegment] = []
    position = 0
    for match in _PAUSE_MARKER_RE.finditer(paragraph):
        text = _clean_text(paragraph[position : match.start()])
        pause = _duration(match)
        if text:
            result.append(SpeechSegment(text=text, pause_after=pause))
        elif result:
            result[-1] = SpeechSegment(
                text=result[-1].text,
                pause_after=max(result[-1].pause_after, pause),
            )
        position = match.end()
    tail = _clean_text(paragraph[position:])
    if tail:
        result.append(SpeechSegment(text=tail))
    return result


def _clean_text(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()
