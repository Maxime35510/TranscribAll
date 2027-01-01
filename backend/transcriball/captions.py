"""Caption parsing and transcript cleanup. Never adds words that were not in the source."""
from __future__ import annotations

import html
import json
import re
import unicodedata
from dataclasses import asdict, dataclass, field

from .annotations import strip_annotations


@dataclass
class Segment:
    start: float
    end: float
    text: str
    flags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        data = asdict(self)
        data["start"] = round(self.start, 2)
        data["end"] = round(self.end, 2)
        return data


CJK_LANGUAGES = {"zh", "ja", "th", "lo", "my", "km", "yue"}
# Only real caption markup. Anything else in angle brackets is text somebody wrote or said.
_TAG_RE = re.compile(r"</?(?:c|i|b|u|v|lang|ruby|rt|font)(?:[.\s][^<>]*)?>|<(?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3}>",
                     re.IGNORECASE)
_WORD_TIME_RE = re.compile(r"<(?:\d+:)?\d{1,2}:\d{2}\.\d{3}>")  # YouTube's word-by-word rolling captions
# Zero-width joiners stay: they carry meaning in several scripts and in emoji.
_INVISIBLE_RE = re.compile(r"[\u200b\u2060\ufeff\u00ad]")
_TIME_RE = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
# Cues end at an empty line. A line of spaces belongs to the cue, unless a new cue follows it.
_BLOCK_RE = re.compile(r"\n\n|\n[ \t]+\n(?=(?:[^\n]*\n)?[^\n]*-->)")


def base_language(code: str | None) -> str:
    return (code or "").split("-")[0].lower()


def clean_line(text: str) -> str:
    text = html.unescape(_TAG_RE.sub("", text))
    text = _INVISIBLE_RE.sub("", text)
    text = unicodedata.normalize("NFC", text.replace("\xa0", " "))
    return " ".join(text.split())


def parse_json3(raw: str) -> list[Segment]:
    events = json.loads(raw).get("events", [])
    segments: list[Segment] = []
    for event in events:
        parts = event.get("segs")
        if not parts:
            continue
        text = "".join(part.get("utf8", "") for part in parts)
        if not text.strip():
            continue
        start = event.get("tStartMs", 0) / 1000
        segments.append(Segment(start, start + event.get("dDurationMs", 0) / 1000, text))
    return segments


def _seconds(match: re.Match) -> float:
    hours, minutes, seconds, millis = match.groups()
    return int(hours or 0) * 3600 + int(minutes) * 60 + int(seconds) + int(millis.ljust(3, "0")) / 1000


def parse_vtt(raw: str) -> list[Segment]:
    """Parse WebVTT or SRT. Each returned segment keeps the cue's lines separated by newlines."""
    segments: list[Segment] = []
    for block in _BLOCK_RE.split(raw.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")):
        lines = block.split("\n")
        for index, line in enumerate(lines):
            if "-->" not in line:
                continue
            times = list(_TIME_RE.finditer(line))
            if len(times) >= 2:
                body = [l for l in lines[index + 1:] if l.strip()]
                if body:
                    segments.append(Segment(_seconds(times[0]), _seconds(times[1]), "\n".join(body)))
            break
    return segments


def _carried_over(previous: list[str], lines: list[str]) -> int:
    """How many lines at the top of a rolling cue are the bottom lines of the one before."""
    for count in range(min(len(previous), len(lines)), 0, -1):
        if lines[:count] == previous[-count:]:
            return count
    return 0


def clean_segments(segments: list[Segment], language: str | None = None,
                   drop_sound_tags: bool = False) -> list[Segment]:
    """Tidy caption or recognition output without removing anything that may have been said.

    A repeated line is only dropped when the source proves it is a rolling caption: word timing
    markup, no pause between the two cues, and the line carried from the bottom to the top.
    """
    rolling = any(_WORD_TIME_RE.search(seg.text) for seg in segments)
    result: list[Segment] = []
    previous_lines: list[str] = []
    previous_end = 0.0
    for seg in sorted(segments, key=lambda s: s.start):
        lines = []
        for line in seg.text.split("\n"):
            line = clean_line(line)
            if drop_sound_tags:
                line = strip_annotations(line)
            if line and line != "♪":
                lines.append(line)
        if not lines:
            continue
        start, end = seg.start, max(seg.end, seg.start)
        fresh = lines
        if rolling:
            if previous_lines and start <= previous_end + 0.05:
                fresh = lines[_carried_over(previous_lines, lines):]
            previous_lines, previous_end = lines, end
        text = " ".join(fresh)
        if not text:
            if result:
                result[-1].end = max(result[-1].end, end)
            continue
        # The same cue delivered twice (identical text at the same time).
        if result and result[-1].text == text and abs(start - result[-1].start) < 0.05:
            result[-1].end = max(result[-1].end, end)
            continue
        result.append(Segment(start, end, text, list(seg.flags)))
    return result


def to_text(segments: list[Segment], language: str | None = None) -> str:
    """Join segments into readable paragraphs (split on long pauses or long sentences)."""
    joiner = "" if base_language(language) in CJK_LANGUAGES else " "
    paragraphs: list[str] = []
    current = ""
    last_end = 0.0
    for seg in segments:
        sentence_end = current.endswith((".", "!", "?", "。", "！", "？", "…", "؟", "।"))
        if current and (seg.start - last_end > 4 or (len(current) > 500 and sentence_end) or len(current) > 1200):
            paragraphs.append(current)
            current = ""
        current = f"{current}{joiner}{seg.text}" if current else seg.text
        last_end = seg.end
    if current:
        paragraphs.append(current)
    return "\n\n".join(paragraphs)


def parse_captions(fmt: str, raw: str) -> list[Segment]:
    if fmt == "json3":
        return parse_json3(raw)
    if fmt in ("vtt", "srt"):
        return parse_vtt(raw)
    raise ValueError(f"Unsupported caption format: {fmt}")
