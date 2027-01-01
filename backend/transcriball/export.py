"""TXT and ZIP generation."""
from __future__ import annotations

import json
import zipfile
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import BinaryIO

from .filenames import assign_filenames

METHOD_LABELS = {
    "manual_captions": "Original captions",
    "auto_captions": "Automatic captions",
    "whisper": "Audio transcription (Faster-Whisper)",
}


def timestamp(seconds: float) -> str:
    total = int(seconds)
    return f"{total // 3600:02d}:{total % 3600 // 60:02d}:{total % 60:02d}"


REVIEW_MARK = " [needs review]"
MANIFEST_NAME = "review_warnings.txt"
VERSIONS_NAME = "several_versions.txt"


def method_label(transcript: dict) -> str:
    if transcript["method"] == "manual_captions" and (transcript.get("evidence") or {}).get("provenance") == "unverified":
        return "Captions (original language not confirmed)"
    return METHOD_LABELS.get(transcript["method"], transcript["method"])


def _completeness(transcript: dict) -> str:
    if transcript["method"] != "whisper":
        return "caption timing only; the text was not compared with the audio"
    if (transcript.get("evidence") or {}).get("coverage_evidence") == "speech detector on the audio":
        return "compared with the speech an automatic detector found in the audio"
    return "not compared with the audio"


def review_lines(transcript: dict) -> list[str]:
    """Keep the automatic verdict separate from the optional human check."""
    quality = transcript.get("quality")
    if not quality:
        lines = ["Review status: Automatic checks unknown"]
    elif quality == "completed":
        lines = ["Review status: Automated checks passed; accuracy is not guaranteed"]
    else:
        lines = [f"Review status: {'NEEDS REVIEW' if quality == 'needs_review' else 'REJECTED'}"]
    if checked := transcript.get("verified_at"):
        lines.append(f"Checked by a person: marked on {datetime.fromtimestamp(checked):%Y-%m-%d}")
    else:
        lines.append("Human verification: unchecked")
    lines.append(f"Completeness: {_completeness(transcript)}")
    for note in (transcript.get("evidence") or {}).get("notes", []):
        if note not in (transcript.get("warnings") or []):
            lines.append(f"Note: {' '.join(note.split())}")
    return lines + [f"Warning: {' '.join(w.split())}" for w in transcript.get("warnings") or []]


def format_txt(transcript: dict, headers: bool = True, timestamps: bool = False) -> str:
    """transcript needs: title, url, language, method, text, segments (list of dicts).

    A transcript that needs review says so even without headers.
    """
    if timestamps and transcript.get("segments"):
        body = "\n".join(
            f"[{timestamp(s['start'])}] {s['text']}{' (low confidence)' if 'low_confidence' in s.get('flags', []) else ''}"
            for s in transcript["segments"])
    else:
        body = transcript["text"]
    method = method_label(transcript)
    if transcript.get("model"):
        method += f", model {transcript['model']}"
    if not headers:
        lines = [*review_lines(transcript), f"Method: {method}"]
        return "\n".join(lines) + f"\n\n{body}\n"
    title = " ".join((transcript.get("title") or "").split())
    head = [f"Title: {title}", f"Source: {transcript['url']}",
            f"Language: {transcript.get('language') or 'unknown'}", f"Method: {method}", *review_lines(transcript)]
    return "\n".join(head) + f"\n\nTRANSCRIPT\n\n{body}\n"


def file_name(transcript: dict, base: str) -> str:
    return f"{base}{REVIEW_MARK}.txt" if transcript.get("quality") == "needs_review" else f"{base}.txt"


def _manifest(included: list[tuple[str, dict]], excluded: list[dict]) -> str:
    lines = ["Transcripts that need review, or were left out of this archive.",
             "Automated checks cannot show that a transcript is accurate or complete.", ""]
    for name, transcript in included:
        lines += [name, *(f"  - {' '.join(w.split())}" for w in transcript.get("warnings") or []), ""]
    for entry in excluded:
        title = " ".join((entry.get("title") or "").split())
        lines += [f"{title} ({entry['video_id']}): not included, {entry['reason']}",
                  *(f"  - {' '.join(w.split())}" for w in entry.get("warnings") or []), ""]
    return "\r\n".join(lines)


def build_zip(destination: Path | BinaryIO, transcripts: list[dict], failed_urls: list[str] | None = None,
              invalid_lines: list[str] | None = None, report: dict | None = None,
              headers: bool = True, timestamps: bool = False,
              load: Callable[[dict], dict] | None = None, excluded: list[dict] | None = None,
              note_versions: bool = False) -> list[str]:
    """Write the archive and return the transcript file names in input order.

    With ``load``, ``transcripts`` only needs what naming takes (title, video_id, quality), and each
    full transcript is fetched as it is written, so memory does not grow with their length.
    """
    reserved = ("failed_urls.txt", "batch_report.json", MANIFEST_NAME, VERSIONS_NAME)
    names = assign_filenames(
        [(t.get("title"), t["video_id"]) for t in transcripts], reserved,
        [REVIEW_MARK if t.get("quality") == "needs_review" else "" for t in transcripts])
    review: list[tuple[str, dict]] = []
    with zipfile.ZipFile(destination, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, row in zip(names, transcripts):
            transcript = load(row) if load else row
            if transcript.get("quality") == "needs_review":
                review.append((name, {"warnings": transcript.get("warnings")}))
            text = format_txt(transcript, headers, timestamps).replace("\n", "\r\n")
            archive.writestr(name, text.encode("utf-8", "replace"))
        if review or excluded:
            archive.writestr(MANIFEST_NAME, _manifest(review, excluded or []).encode("utf-8", "replace"))
        if note_versions:
            several: dict[str, list[str]] = {}
            for name, row in zip(names, transcripts):
                several.setdefault(row["video_id"], []).append(
                    f"  - {name} ({row.get('method')}, {row.get('model') or 'no model'})")
            lines = [line for video, found in several.items() if len(found) > 1
                     for line in (f"{video}: {len(found)} selected versions", *found)]
            if lines:
                archive.writestr(VERSIONS_NAME, "\r\n".join(lines).encode("utf-8", "replace"))
        if failed_urls is not None:
            # Lines starting with # are ignored on import, so this file can be re-imported as is.
            lines = list(failed_urls)
            lines += [f"# invalid input: {' '.join(v.split())}" for v in invalid_lines or []]
            archive.writestr("failed_urls.txt", "".join(f"{l}\r\n" for l in lines).encode("utf-8", "replace"))
        if report is not None:
            report = {**report, "files": {t["video_id"]: n for n, t in zip(names, transcripts)}}
            archive.writestr("batch_report.json",
                             json.dumps(report, indent=2, ensure_ascii=False).encode("utf-8", "replace"))
    return names
