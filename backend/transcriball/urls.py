"""YouTube URL validation, normalisation and deduplication."""
from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlsplit

from .redact import redact

VIDEO_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
YOUTUBE_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"}
NOCOOKIE_HOSTS = {"youtube-nocookie.com", "www.youtube-nocookie.com"}
SHORT_HOSTS = {"youtu.be", "www.youtu.be"}
PATH_PREFIXES = ("shorts", "embed", "live", "v")


class InvalidURL(ValueError):
    pass


@dataclass
class ParsedInput:
    valid: list[dict] = field(default_factory=list)  # {video_id, url, original}
    invalid: list[dict] = field(default_factory=list)  # {line, value, reason}
    duplicates: int = 0


def canonical_url(video_id: str) -> str:
    return f"https://www.youtube.com/watch?v={video_id}"


def extract_video_id(raw: str) -> str:
    """Return the 11-character video ID, or raise InvalidURL with a readable reason."""
    text = raw.strip().strip("<>\"'")
    if not text:
        raise InvalidURL("Empty line")
    if any(c.isspace() or ord(c) < 32 for c in text) or "\\" in text:
        raise InvalidURL("Not a single URL")
    if "://" not in text:
        text = "https://" + text
    try:
        parts = urlsplit(text)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise InvalidURL("Malformed URL") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise InvalidURL("Only http and https URLs are accepted")
    if parts.username or parts.password or port not in (None, 80, 443):
        raise InvalidURL("URL contains credentials or an unusual port")

    segments = [s for s in parts.path.split("/") if s]
    if host in SHORT_HOSTS:
        video_id = segments[0] if len(segments) == 1 else ""
    elif host in YOUTUBE_HOSTS or host in NOCOOKIE_HOSTS:
        if segments == ["watch"] and host in YOUTUBE_HOSTS:
            video_id = parse_qs(parts.query).get("v", [""])[0]
        elif len(segments) == 2 and segments[0] in PATH_PREFIXES:
            video_id = segments[1]
        else:
            raise InvalidURL("Not a single-video YouTube URL (playlists and channels are not supported)")
    else:
        raise InvalidURL("Not a YouTube domain")

    if not VIDEO_ID_RE.fullmatch(video_id):
        raise InvalidURL("Missing or malformed video ID")
    return video_id


def parse_entries(entries: list[tuple[int, str]]) -> ParsedInput:
    result = ParsedInput()
    seen: set[str] = set()
    for line_no, value in entries:
        try:
            video_id = extract_video_id(value)
        except InvalidURL as exc:
            # Stored and shown with the batch, so without anything private that was pasted by mistake.
            result.invalid.append({"line": line_no, "value": redact(value.strip()[:2000])[:300],
                                   "reason": str(exc)})
            continue
        if video_id in seen:
            result.duplicates += 1
            continue
        seen.add(video_id)
        result.valid.append({"video_id": video_id, "url": canonical_url(video_id), "original": value.strip()})
    return result


def parse_text(text: str) -> ParsedInput:
    """One URL per line. Blank lines and lines starting with # are ignored.

    Several URLs pasted on one line (separated by spaces or commas) are also accepted.
    """
    entries: list[tuple[int, str]] = []
    for number, line in enumerate(text.lstrip("\ufeff").splitlines(), 1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        tokens = [t for t in re.split(r"[\s,;]+", line) if t]
        urls = [t for t in tokens if _looks_like_url(t)]
        if len(urls) > 1 and len(urls) == len(tokens):
            entries.extend((number, t) for t in urls)
        else:
            entries.append((number, line))
    return parse_entries(entries)


def parse_csv(text: str) -> ParsedInput:
    """Take every cell that looks like a URL; other cells (headers, titles) are ignored."""
    text = text.lstrip("\ufeff")
    try:
        dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    try:
        entries = [
            (number, cell.strip())
            for number, row in enumerate(csv.reader(io.StringIO(text), dialect), 1)
            for cell in row
            if _looks_like_url(cell.strip())
        ]
    except csv.Error as exc:
        raise ValueError("The CSV file could not be read: a field is too large or quoting is broken.") from exc
    return parse_entries(entries)


def _looks_like_url(value: str) -> bool:
    lowered = value.lower()
    return lowered.startswith(("http://", "https://", "www.")) or "youtu.be/" in lowered or "youtube.com/" in lowered
