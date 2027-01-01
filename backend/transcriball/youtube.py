"""yt-dlp provider. No cookies, no sign-in, and no video files are kept."""
from __future__ import annotations

import logging
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, urlsplit

from . import netguard
from .captions import base_language
from .errors import Cancelled, PipelineError, classify
from .urls import canonical_url

log = logging.getLogger(__name__)
FORMAT_PREFERENCE = ("json3", "vtt")
MAX_CAPTION_BYTES = 30 * 1024 * 1024
MAX_AUDIO_BYTES = 1500 * 1024 * 1024  # one recording's temporary download
MIN_FREE_BYTES = 200 * 1024 * 1024  # a download stops before the disk is full


def _original_tracks(formats: list[dict]) -> list[dict]:
    return [f for f in formats if "original" in (f.get("format_note") or "").lower()
            and "dubbed" not in (f.get("format_note") or "").lower()]


def audio_only_format(ctx: dict):
    """yt-dlp supplies formats sorted worst to best. A default dub is not the original."""
    audio = [f for f in ctx["formats"] if f.get("vcodec") == "none"
             and f.get("acodec") and f["acodec"] != "none" and not f.get("has_drm")]
    original = _original_tracks(audio)
    if original:
        yield original[-1]
    elif audio and not _original_tracks(ctx["formats"]) and len({
            base_language(f.get("language")) for f in audio if f.get("language")}) <= 1:
        for candidate in reversed(audio):
            if "dubbed" not in (candidate.get("format_note") or "").lower():
                yield candidate
                break


@dataclass
class VideoInfo:
    video_id: str
    title: str
    duration: float | None = None
    language: str | None = None
    live_status: str | None = None
    manual: dict = field(default_factory=dict)  # language -> [{ext, url}]
    automatic: dict = field(default_factory=dict)


@dataclass
class CaptionTrack:
    kind: str  # manual | auto
    language: str
    fmt: str
    url: str
    note: str | None = None
    provenance: str = "original"  # original | unverified (may not be in the spoken language)
    alternates: tuple = ()  # (format, url) of the same track, tried when the first cannot be read


def _is_translated(url: str) -> bool:
    return "tlang" in parse_qs(urlsplit(url).query)


def _usable_formats(formats: list[dict]) -> list[tuple[str, str]]:
    """Readable documents of one track, best first. Machine translations are left out."""
    found = []
    for ext in FORMAT_PREFERENCE:
        for entry in formats:
            url = entry.get("url")
            # HLS entries are playlists of fragments, not a caption document.
            if entry.get("ext") == ext and url and not str(entry.get("protocol", "")).startswith("m3u8") \
                    and not _is_translated(url):
                found.append((ext, url))
                break
    return found


def original_language(info: VideoInfo) -> str | None:
    """The spoken language, when YouTube tells us."""
    originals = {base_language(key) for key in info.automatic if key.endswith("-orig")}
    # YouTube also marks ASR on automatic dubs as "-orig".
    return base_language(info.language) or (next(iter(originals)) if len(originals) == 1 else None)


def select_tracks(info: VideoInfo, requested: str = "auto") -> list[CaptionTrack]:
    """Candidates in priority order: manual captions, then automatic captions. Machine translations
    are never selected. A manual track is only "original" when it is in the reported spoken language."""
    manual = {k: v for k, v in info.manual.items() if k != "live_chat" and _usable_formats(v)}
    spoken = original_language(info)
    target = base_language(requested) if requested != "auto" else spoken
    tracks: list[CaptionTrack] = []

    def add(kind: str, language: str, formats: list[dict], note: str | None = None,
            provenance: str = "original") -> None:
        found = _usable_formats(formats)
        if found:
            tracks.append(CaptionTrack(kind, language, *found[0], note, provenance, tuple(found[1:])))

    unknown = "YouTube did not report the spoken language; check that these captions are not a translation."
    if target:
        matching = sorted((k for k in manual if base_language(k) == target),
                          key=lambda k: (k != requested, k != info.language, k != target, k))
        if not spoken:
            doubt = unknown
        elif spoken != target:
            doubt = (f"YouTube reports the spoken language as '{spoken}', so these '{target}' captions may be a "
                     "translation.")
        else:
            doubt = None
        for key in matching:
            add("manual", key, manual[key], doubt, "unverified" if doubt else "original")
    elif len(manual) == 1:
        key, formats = next(iter(manual.items()))
        add("manual", key, formats, unknown, "unverified")

    automatic = {k: v for k, v in info.automatic.items() if k != "live_chat"}
    originals = [k for k in automatic if k.endswith("-orig")]
    if originals:
        keys = [k for k in originals if target == spoken == base_language(k)]
    else:
        keys = [k for k in automatic if target and base_language(k) == target]
    for key in keys:
        add("auto", key.removesuffix("-orig"), automatic[key])
    return tracks


def _check_budget(downloaded: int, directory: Path) -> None:
    if downloaded > MAX_AUDIO_BYTES:
        raise PipelineError("too_long", f"The audio is larger than {MAX_AUDIO_BYTES // 2**20} MB.")
    if downloaded and shutil.disk_usage(directory).free < MIN_FREE_BYTES:
        raise PipelineError("disk_full", "The disk is almost full; the download was stopped.")


class _QuietLogger:
    def __init__(self) -> None:
        self.messages: list[str] = []

    def debug(self, message: str) -> None:
        pass

    def info(self, message: str) -> None:
        pass

    def warning(self, message: str) -> None:
        self.messages.append(message)

    def error(self, message: str) -> None:
        self.messages.append(message)


class YouTubeProvider:
    def _options(self, logger: _QuietLogger, **extra) -> dict:
        return {
            "quiet": True, "no_warnings": False, "logger": logger, "noplaylist": True, "check_formats": False,
            "socket_timeout": 30, "retries": 2, "extractor_retries": 1,
            # yt-dlp needs a JavaScript runtime for YouTube; either one works.
            "js_runtimes": {"deno": {}, "node": {}},
            **extra,
        }

    def _error(self, exc: Exception, logger: _QuietLogger) -> PipelineError:
        detail = str(exc).replace("\x1b[0;31m", "").replace("\x1b[0m", "")
        category = classify(detail)
        if logger.messages:
            detail += "\n" + "\n".join(logger.messages[-5:])
        return PipelineError(category, detail[:4000])

    def fetch_metadata(self, video_id: str) -> VideoInfo:
        from yt_dlp import YoutubeDL
        logger = _QuietLogger()
        try:
            with netguard.guarded(), \
                    YoutubeDL(self._options(logger, skip_download=True, ignore_no_formats_error=True)) as ydl:
                data = ydl.extract_info(canonical_url(video_id), download=False)
        except Exception as exc:
            raise self._error(exc, logger) from exc
        if not data:
            raise PipelineError("unavailable", "No information returned for this video.")
        if data.get("availability") in ("private", "premium_only", "subscriber_only", "needs_auth"):
            raise PipelineError("restricted", f"Availability: {data['availability']}")
        # With ignore_no_formats_error, hard failures can surface as an empty result.
        if not data.get("duration") and not data.get("subtitles") and not data.get("automatic_captions") \
                and data.get("live_status") not in ("is_live", "is_upcoming") and not data.get("formats"):
            message = "\n".join(logger.messages) or "No playable data returned for this video."
            category = classify(message)
            raise PipelineError("unavailable" if category == "unknown" else category, message[:4000])
        original = _original_tracks(data.get("formats") or [])
        language = next((f["language"] for f in original if f.get("language")), data.get("language"))
        return VideoInfo(
            video_id=video_id, title=data.get("title") or video_id, duration=data.get("duration"),
            language=language, live_status=data.get("live_status"),
            manual=data.get("subtitles") or {}, automatic=data.get("automatic_captions") or {})

    def fetch_caption(self, track: CaptionTrack) -> str:
        from yt_dlp import YoutubeDL
        if not netguard.allowed_url(track.url):
            raise PipelineError("unknown", "Caption URL points outside YouTube; refused.")
        logger = _QuietLogger()
        data = bytearray()
        try:
            with netguard.guarded(youtube_only=True), YoutubeDL(self._options(logger)) as ydl:
                response = ydl.urlopen(track.url)  # redirects are checked by the guard as they connect
                final = getattr(response, "url", None)
                if final and not netguard.allowed_url(final):  # also when a proxy resolved the names
                    raise netguard.BlockedDestination(urlsplit(final).hostname or "", "redirected outside YouTube")
                headers = getattr(response, "headers", None) or {}
                while len(data) <= MAX_CAPTION_BYTES and (chunk := response.read(65536)):
                    data += chunk
        except Exception as exc:
            error = self._error(exc, logger)
            refused = str(exc).lower()
            if "refused to connect to" in refused:
                # Google's "unusual traffic" page is a bot check: stop, do not try another track.
                error = PipelineError("bot_check" if "google.com" in refused else "restricted", error.detail)
                raise error from exc
            if "http error 403" in str(exc).lower():  # refused: do not try other tracks
                error = PipelineError("restricted", error.detail)
            raise error from exc
        if len(data) > MAX_CAPTION_BYTES:
            raise PipelineError("captions_incomplete", "The caption document is too large and was not used.")
        expected = headers.get("Content-Length")
        if expected and not headers.get("Content-Encoding") and len(data) < int(expected):
            raise PipelineError("network", f"Caption download was cut off ({len(data)} of {expected} bytes).")
        return data.decode("utf-8", "replace")

    def download_audio(self, video_id: str, directory: Path, on_progress: Callable[[float], None],
                       should_cancel: Callable[[], bool]) -> Path:
        """Temporary audio only. The caller deletes the directory afterwards."""
        from yt_dlp import YoutubeDL
        directory.mkdir(parents=True, exist_ok=True)
        logger = _QuietLogger()

        def hook(status: dict) -> None:
            if should_cancel():
                raise Cancelled
            _check_budget(status.get("downloaded_bytes") or 0, directory)
            total = status.get("total_bytes") or status.get("total_bytes_estimate")
            if total and status.get("downloaded_bytes"):
                on_progress(min(status["downloaded_bytes"] / total, 1.0))

        options = self._options(
            logger,
            format=audio_only_format,
            outtmpl=str(directory / "audio.%(ext)s"), progress_hooks=[hook], overwrites=True,
            ffmpeg_location=shutil.which("ffmpeg"),
        )
        try:
            with netguard.guarded(), YoutubeDL(options) as ydl:
                ydl.download([canonical_url(video_id)])
        except (Cancelled, PipelineError):
            raise
        except Exception as exc:
            if should_cancel():
                raise Cancelled from exc
            if "requested format is not available" in str(exc).lower():
                raise PipelineError("audio_unavailable", "No audio-only stream is available for this video.") from exc
            raise self._error(exc, logger) from exc
        files = [p for p in directory.glob("audio.*") if p.suffix not in (".part", ".ytdl")]
        if not files:
            raise PipelineError("audio_failed", "No audio file was produced.")
        return files[0]
