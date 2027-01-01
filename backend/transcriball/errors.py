"""Human-readable error categories and classification of raw exceptions."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Category:
    title: str
    message: str
    transient: bool = False


CATEGORIES: dict[str, Category] = {
    "invalid_url": Category("Invalid URL", "This is not a supported YouTube video URL."),
    "unavailable": Category("Video unavailable", "The video does not exist, was removed, or is blocked in your region."),
    "restricted": Category("Private or restricted", "The video is private, members-only or age-restricted. TranscribAll does not bypass access restrictions."),
    "live_or_upcoming": Category("Live or upcoming", "The stream has not finished yet. Retry once the recording is available."),
    "captions_unavailable": Category("Captions unavailable", "No captions in the spoken language. Use 'Retry using audio' if you are authorised to access the audio."),
    "language_unknown": Category("Spoken language unknown", "YouTube did not say which language is spoken and there are captions in several. Retry and choose the language."),
    "captions_incomplete": Category("Captions incomplete", "The captions look incomplete or unusable. You can retry using audio transcription."),
    "network": Category("Network problem", "The connection timed out or failed.", transient=True),
    "rate_limited": Category("Rate limited", "YouTube asked us to slow down. Requests are paused for a while.", transient=True),
    "bot_check": Category("Verification required", "YouTube is asking for a sign-in or bot check. All batches were paused; wait before resuming."),
    "audio_not_authorized": Category("Audio access not confirmed", "Use 'Retry using audio' and confirm that you are authorised to access the audio."),
    "audio_unavailable": Category("Audio-only stream unavailable", "YouTube offered no usable audio-only stream. Try captions instead."),
    "audio_failed": Category("Audio transcription failed", "The audio could not be downloaded or transcribed."),
    "empty_transcript": Category("No speech found", "Audio transcription produced no usable text."),
    "disk_full": Category("Not enough disk space", "Free some space, then retry."),
    "gpu_memory": Category("GPU memory error", "The graphics card ran out of memory. Choose a smaller model or CPU mode.", transient=True),
    "dependency": Category("Dependency problem", "A required component is missing or outdated. Check the Diagnostics page or run update.bat."),
    "model_missing": Category("Whisper model not ready", "Download or repair the model in Settings, then retry."),
    "transcript_rejected": Category("Transcript rejected", "Too much of the speech is missing. The text is kept for inspection but not exported. Retry with other audio settings."),
    "transcript_deleted": Category("Transcript deleted", "This transcript was permanently deleted from the library. Retry to create it again."),
    "too_long": Category("Recording too long", "This recording is longer than the limit set in Settings."),
    "engine_crashed": Category("Recognition process stopped", "Speech recognition crashed or stopped responding. Other videos continue. Try a smaller model or CPU mode."),
    "interrupted": Category("Repeatedly interrupted", "Processing stopped unexpectedly several times. Try a smaller model or CPU mode."),
    "unknown": Category("Unexpected error", "Something went wrong. See the technical details."),
}


# Failures where transcribing the audio could succeed (not removed, private or unfinished videos).
AUDIO_RETRY_CATEGORIES = (
    "captions_unavailable", "captions_incomplete", "language_unknown", "audio_not_authorized", "audio_failed",
    "empty_transcript", "transcript_rejected", "model_missing", "disk_full", "gpu_memory", "interrupted", "dependency",
    "engine_crashed", "too_long",
)


class PipelineError(Exception):
    def __init__(self, category: str, detail: str = ""):
        super().__init__(detail or CATEGORIES[category].title)
        self.category = category
        self.detail = detail


class Cancelled(Exception):
    """Raised inside a worker when the user cancelled or skipped the item."""


# Order matters: the first matching rule wins.
_RULES: list[tuple[str, tuple[str, ...]]] = [
    ("bot_check", ("not a bot", "captcha")),
    ("rate_limited", ("http error 429", "too many requests", "rate-limit", "rate limit")),
    ("restricted", ("private video", "video is private", "members-only", "members only", "join this channel",
                    "confirm your age", "age-restricted", "age restricted", "sign in", "drm protected")),
    ("live_or_upcoming", ("live event will begin", "premieres in", "this live event", "is offline")),
    ("unavailable", ("video unavailable", "video is unavailable", "not available", "has been removed",
                     "does not exist", "has been terminated", "copyright", "http error 404", "http error 410")),
    ("disk_full", ("no space left", "not enough space", "errno 28", "disk is full")),
    ("gpu_memory", ("out of memory", "cuda_error_out_of_memory", "failed to allocate")),
    ("dependency", ("cublas", "cudnn", ".dll", "javascript runtime", "js runtime", "n challenge",
                    "requested format is not available", "ffmpeg not found", "ffmpeg is not installed",
                    "no module named")),
    ("network", ("timed out", "timeout", "connection", "getaddrinfo", "name resolution", "network is unreachable",
                 "http error 5", "ssl", "incomplete read", "incompleteread", "remote end closed",
                 "unable to download webpage", "unable to download api page")),
]


def classify(exc: BaseException | str) -> str:
    text = str(exc).lower()
    if isinstance(exc, (TimeoutError, ConnectionError)):
        return "network"
    if isinstance(exc, MemoryError):
        return "unknown"
    for category, needles in _RULES:
        if any(needle in text for needle in needles):
            return category
    return "unknown"
