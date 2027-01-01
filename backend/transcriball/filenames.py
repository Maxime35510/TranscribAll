"""Windows-safe file names derived from video titles."""
from __future__ import annotations

from collections import Counter
import re
import unicodedata

MAX_LENGTH = 120
_INVALID_RE = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_BIDI_RE = re.compile(r"[\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_RESERVED = {"CON", "PRN", "AUX", "NUL", "CLOCK$", "CONIN$", "CONOUT$",
             *(f"{p}{n}" for p in ("COM", "LPT") for n in "0123456789¹²³")}


def _truncate(name: str, limit: int) -> str:
    """Limit by UTF-16 code units (what NTFS counts) without splitting a character."""
    used, out = 0, []
    for char in name:
        used += 2 if ord(char) > 0xFFFF else 1
        if used > limit:
            break
        out.append(char)
    return "".join(out)


def sanitize(title: str | None, fallback: str = "untitled", limit: int = MAX_LENGTH) -> str:
    name = unicodedata.normalize("NFC", title or "")
    name = _BIDI_RE.sub("", name.encode("utf-8", "ignore").decode())
    name = _INVALID_RE.sub(" ", name)
    name = " ".join(name.split()).strip(" .")
    name = _truncate(name, limit).strip(" .")
    if not name:
        return fallback
    if name.split(".")[0].rstrip().upper() in _RESERVED:
        name = f"_{name}"
    return name


def _key(name: str) -> str:
    # Include Windows uppercase equivalents as well as Unicode case folding.
    return unicodedata.normalize("NFC", name.casefold().upper())


def assign_filenames(videos: list[tuple[str | None, str]], reserved: tuple[str, ...] = (),
                     suffixes: list[str] | None = None) -> list[str]:
    """Allocate final TXT names in order. Never change a name after reserving it."""
    titles = [sanitize(title, fallback=video_id) for title, video_id in videos]
    counts = Counter(map(_key, titles))
    taken = {_key(name) for name in reserved}
    result = []
    next_version = {}
    if suffixes is None:
        suffixes = [""] * len(videos)
    for title, (_, video_id), mark in zip(titles, videos, suffixes, strict=True):
        identity = (_key(title), _key(video_id), mark)
        version = next_version.get(identity, int(counts[_key(title)] > 1))
        while True:
            suffix = mark
            if version:
                suffix += f" [{video_id}]"
            if version > 1:
                suffix += f" ({version})"
            stem = _truncate(title, MAX_LENGTH - len(suffix)).rstrip(" .")
            candidate = f"{stem}{suffix}.txt"
            key = _key(candidate)
            version += 1
            if key not in taken:
                taken.add(key)
                result.append(candidate)
                next_version[identity] = max(2, version)
                break
    return result
