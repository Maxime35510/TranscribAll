"""Progress and ETA calculations. An ETA is only produced from measured work of the same kind."""
from __future__ import annotations

import math

from .db import ACTIVE, QUEUED

MIN_SAMPLES = 3
# One recording this long says enough about the speed of recognition on this computer.
ENOUGH_AUDIO_SECONDS = 600
AUDIO_STAGES = ("audio_queued", "downloading", "transcribe_queued", "transcribing")


def estimate_remaining(groups: list[dict], caption_workers: int = 1) -> int | None:
    """Seconds of processing left, or None where what was measured cannot say.

    ``groups`` are rows of a batch's items, grouped so that each has one status, one kind
    (``whisper``: finished by recognition) and one ``force_audio``. Captions are fetched side by
    side; recognition runs one recording at a time and takes time in proportion to its length.
    Waiting (pauses, retry delays, cool-downs) is not part of the estimate.
    """
    captions = captions_seconds = whisper = audio_seconds = audio_media = 0
    certain = uncertain = certain_known = uncertain_known = 0
    certain_media = uncertain_media = 0.0
    for g in groups:
        if g["status"] in ("completed", "failed"):
            if g["whisper"]:
                whisper += g["measured"] or 0
                audio_seconds += g["timed_seconds"] or 0
                audio_media += g["timed_media"] or 0
            else:
                captions += g["measured"] or 0
                captions_seconds += g["seconds"] or 0
        elif g["status"] in QUEUED or g["status"] in ACTIVE:
            if g["force_audio"] or g["status"] in AUDIO_STAGES:
                certain += g["n"]
                certain_known += g["known"] or 0
                certain_media += g["media"] or 0
            else:
                uncertain += g["n"]
                uncertain_known += g["known"] or 0
                uncertain_media += g["media"] or 0
    if not certain + uncertain:
        return None
    done = captions + whisper
    if uncertain and done < MIN_SAMPLES:
        return None
    share = whisper / done if done else 0.0
    need_captions, need_audio = uncertain * (1 - share), certain + uncertain * share
    total = 0.0
    if need_captions:
        if not captions:
            return None
        total += need_captions * captions_seconds / captions / max(1, caption_workers)
    if need_audio:
        if not audio_media or (whisper < MIN_SAMPLES and audio_media < ENOUGH_AUDIO_SECONDS):
            return None
        known = certain_known + uncertain_known
        typical = (certain_media + uncertain_media) / known if known else audio_media / max(1, whisper)
        media = certain_media + (certain - certain_known) * typical
        media += share * (uncertain_media + (uncertain - uncertain_known) * typical)
        total += media * audio_seconds / audio_media
    return round(total)


def compute_stats(status_counts: dict[str, int], cached: int = 0, active_seconds: float = 0,
                  eta: int | None = None) -> dict:
    get = status_counts.get
    total = sum(status_counts.values())
    completed, failed = get("completed", 0), get("failed", 0)
    skipped, cancelled = get("skipped", 0), get("cancelled", 0)
    processing = sum(get(s, 0) for s in ACTIVE)
    pending = sum(get(s, 0) for s in QUEUED)
    processed = completed + failed + skipped + cancelled
    return {
        "total": total, "completed": completed, "failed": failed, "skipped": skipped,
        "cancelled": cancelled, "processing": processing, "pending": pending, "cached": cached,
        "processed": processed,
        # Rounded down: 100 only when nothing is left.
        "percent": math.floor(processed * 1000 / total) / 10 if total else 0.0,
        "elapsed_seconds": round(active_seconds), "eta_seconds": eta, "active_workers": processing,
    }
