"""Remove what should not be stored or shown from error text and rejected input (audit S4)."""
from __future__ import annotations

import logging
import re
from urllib.parse import urlsplit

_URL = re.compile(r"[a-z][a-z0-9+.-]*://[^\s\"'<>)\]]+", re.IGNORECASE)
_HEADER = re.compile(r"\b(authorization|proxy-authorization|cookie|set-cookie|x-goog-[a-z-]+)(\s*[:=]\s*)[^\r\n]+",
                     re.IGNORECASE)
_SECRET = re.compile(r"\b(token|key|apikey|api_key|sig|signature|password|passwd|secret|hf_[a-z]*token)"
                     r"(\s*[=:]\s*)[^\s&\"',;]+", re.IGNORECASE)
# A drive or share path; the file name is kept because it says what failed.
_PATH = re.compile(r"(?:(?<![A-Za-z0-9])[A-Za-z]:[\\/]|\\\\)(?:[^\\/\r\n\"'<>|:*?]+[\\/])*")
_HOME = re.compile(r"/(?:home|Users)/[^/\s\"']+/")
_CREDENTIALS = re.compile(r"[^\s/@:\"']+:[^\s/@\"']+@(?=[\w-]+\.\w)")  # user:password@host without a scheme


def _url(match: re.Match) -> str:
    text = match.group(0)
    try:
        parts = urlsplit(text)
        host = parts.hostname or ""
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return "<url>"
    if parts.scheme.lower() == "file":
        return "file://<path>"
    video = re.search(r"(?:^|&)(v=[A-Za-z0-9_-]{11})(?:&|$)", parts.query)
    query = f"?{video.group(1)}" if video else ""
    if parts.query and parts.query != (video.group(1) if video else ""):
        query += "&…" if video else "?…"
    return f"{parts.scheme}://{host}{port}{parts.path}{query}"


def redact(text: str) -> str:
    text = _URL.sub(_url, text)
    text = _CREDENTIALS.sub("", text)
    text = _HEADER.sub(r"\1\2<removed>", text)
    text = _SECRET.sub(r"\1\2<removed>", text)
    text = _PATH.sub("<path>\\\\", text)
    return _HOME.sub("<home>/", text)


class RedactingFormatter(logging.Formatter):
    """For the console and the log file: the same removal, tracebacks included."""

    def format(self, record: logging.LogRecord) -> str:
        return redact(super().format(record))
