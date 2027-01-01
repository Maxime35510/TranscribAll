"""Automated transcript checks. They find obvious failures; they cannot prove accuracy.

Three outcomes: ``completed`` (no check objected), ``needs_review`` (kept and exportable, but marked)
and ``rejected`` (kept for inspection only). Missing speech can only be detected against the audio,
when a speech detector has seen it. For captions, only their own timing can be checked.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field

from .annotations import is_annotation, strip_annotations
from .captions import CJK_LANGUAGES, Segment, base_language

_MOJIBAKE_RE = re.compile(r"Ã[\x80-\xbf]|â€[™œ\x9d“”˜¦\"]|ï»¿")
QUALITY = {"ok": "completed", "warning": "needs_review", "unusable": "rejected"}


@dataclass
class Report:
    verdict: str = "ok"  # ok | warning | unusable
    warnings: list[str] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def quality(self) -> str:
        return QUALITY[self.verdict]

    def warn(self, message: str) -> None:
        self.warnings.append(message)
        if self.verdict == "ok":
            self.verdict = "warning"

    def reject(self, message: str) -> None:
        self.warnings.append(message)
        self.verdict = "unusable"


def check_timing(segments: list[Segment], duration: float | None) -> tuple[list[Segment], dict]:
    """Make every timestamp finite, ordered and non-negative, and count what was wrong. Text is untouched."""
    problems = {"invalid": 0, "outside": 0, "zero": 0}
    limit = duration + max(5.0, duration * 0.01) if duration and math.isfinite(duration) and duration > 0 else None
    fixed: list[Segment] = []
    previous = 0.0
    for seg in segments:
        start, end = seg.start, seg.end
        bad = not (math.isfinite(start) and math.isfinite(end)) or start < 0 or end < start
        if bad:
            problems["invalid"] += 1
            start = max(start, 0.0) if math.isfinite(start) else previous
            end = max(end, start) if math.isfinite(end) else start
        elif end == start:
            problems["zero"] += 1
        if limit and (end > limit or start >= duration + 2):
            problems["outside"] += 1
        previous = end
        fixed.append(Segment(start, end, seg.text, list(seg.flags)))
    return fixed, problems


def _clock(seconds: float) -> str:
    total = int(seconds)
    hours, minutes, seconds = total // 3600, total % 3600 // 60, total % 60
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


def _merge(spans) -> list[list[float]]:
    merged: list[list[float]] = []
    for start, end in sorted((s, e) for s, e in spans if e > s):
        if merged and start <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], end)
        else:
            merged.append([start, end])
    return merged


def _subtract(spans, covered) -> list[list[float]]:
    """The parts of ``spans`` that ``covered`` (both merged) does not include."""
    left: list[list[float]] = []
    for start, end in spans:
        for a, b in covered:
            if b <= start or a >= end:
                continue
            if a > start:
                left.append([start, a])
            start = max(start, b)
        if start < end:
            left.append([start, end])
    return left


def _total(spans) -> float:
    return sum(e - s for s, e in spans)


def _units(text: str, cjk: bool) -> float:
    return len("".join(text.split())) / 2 if cjk else len(text.split())


def assess(segments: list[Segment], duration: float | None, language: str | None, source: str,
           speech: list | None = None, annotations: list | None = None, timing: dict | None = None) -> Report:
    """Check a transcript.

    source       'captions' or 'whisper'
    speech       [start, end] spans a speech detector found in the audio, when the audio was available
    annotations  [start, end] spans marked as music, applause and the like by the captions
    timing       problems already counted by check_timing, when the segments were cleaned since
    """
    report = Report()
    segments, found = check_timing(segments, duration)
    problems = {k: max(found[k], (timing or {}).get(k, 0)) for k in found}
    text = " ".join(s.text for s in segments)
    spoken = strip_annotations(text)
    categories = [unicodedata.category(c)[0] for c in spoken if not c.isspace()]
    letters = sum(1 for c in categories if c in "LMN")

    if not segments or letters == 0:
        report.reject("Transcript is empty or contains no spoken text.")
        return report

    replacement = text.count("\ufffd") + len(_MOJIBAKE_RE.findall(text))
    if replacement / len(text) > 0.01 or letters / len(categories) < 0.5:
        report.reject("Text appears corrupted (broken encoding or mostly symbols).")

    # A loop is a typical recognition failure. In captions it may well be what was said, so only flag it.
    looping = report.reject if source == "whisper" else report.warn
    repeats = sum(1 for a, b in zip(segments, segments[1:]) if a.text == b.text) / max(len(segments) - 1, 1)
    if len(segments) >= 10 and repeats > 0.5:
        looping("Most fragments are repeated.")
    elif len(segments) >= 10 and repeats > 0.15:
        report.warn("Many consecutive fragments are repeated.")

    cjk = base_language(language) in CJK_LANGUAGES
    units = list("".join(spoken.split())) if cjk else spoken.lower().split()
    size = 12 if cjk else 6
    if len(units) >= size * 8:
        grams = Counter(tuple(units[i:i + size]) for i in range(len(units) - size + 1))
        count = grams.most_common(1)[0][1]
        share = count * size / len(units)
        if count >= 5 and share > 0.5:
            looping("The same phrase loops through most of the transcript.")
        elif count >= 5 and share > 0.25:
            report.warn("A phrase repeats unusually often.")

    low = sum(1 for s in segments if "low_confidence" in s.flags)
    if low:
        report.warn(f"{low} segment(s) have low recognition confidence.")
        report.metrics["low_confidence_segments"] = low

    _check_problems(report, problems, len(segments))
    if duration and math.isfinite(duration) and duration > 0:
        _coverage(report, segments, duration, cjk, source, speech, annotations or [])
    return report


def _check_problems(report: Report, problems: dict, count: int) -> None:
    for key, message in (("invalid", "timestamp(s) were invalid and have been corrected."),
                         ("outside", "line(s) are timed after the end of the video.")):
        if problems[key]:
            severe = report.reject if problems[key] > max(1, count * 0.2) else report.warn
            severe(f"{problems[key]} {message}")
    if problems["zero"] > max(1, count * 0.1):
        report.warn(f"{problems['zero']} line(s) have no duration.")


def _coverage(report: Report, segments: list[Segment], duration: float, cjk: bool, source: str,
              speech: list | None, annotations: list) -> None:
    text_spans, marked, stretched = [], list(annotations), 0
    for seg in segments:
        if is_annotation(seg.text):
            marked.append((seg.start, seg.end))
            continue
        words = _units(strip_annotations(seg.text), cjk)
        # A line cannot account for more time than its words could plausibly take to say.
        plausible = max(8.0, words * 1.5)
        stretched += seg.end - seg.start > 30 and words < (seg.end - seg.start) / 4
        text_spans.append((seg.start, min(seg.end, seg.start + plausible, duration)))
    covered = _merge(text_spans)
    share = _total(covered) / duration
    words = _units(strip_annotations(" ".join(s.text for s in segments)), cjk)
    density = words / (duration / 60)
    tail = min(max(s.end for s in segments) / duration, 1.0)
    report.metrics.update(tail_coverage=round(tail, 3), words_per_minute=round(density, 1),
                          text_coverage=round(share, 3))
    # With speech detection, recognition segments that span a pause are judged by the speech instead.
    if stretched and (speech is None or source == "captions"):
        report.warn(f"{stretched} line(s) have timestamps far longer than their text.")

    if speech is not None:
        _against_speech(report, segments, duration, speech, cjk)
        return
    report.metrics["coverage_evidence"] = ("caption timing only" if source == "captions"
                                           else "recognition timing only")
    accounted = _merge([*covered, *((s, min(e, duration)) for s, e in marked)])
    inner, edge = min(30.0, max(8.0, duration * 0.25)), min(30.0, max(18.0, duration * 0.4))
    gaps = [[round(s, 1), round(e, 1)] for s, e in _subtract([[0.0, duration]], accounted)
            if e - s >= (edge if s <= 0 or e >= duration else inner)]
    report.metrics["gaps"] = gaps
    for start, end in sorted(gaps, key=lambda g: g[0] - g[1])[:3]:
        report.warn(f"No text for {end - start:.0f} s (from {_clock(start)} to {_clock(end)}); "
                    "speech may be missing.")
    if len(gaps) > 3:
        report.warn(f"{len(gaps) - 3} further stretch(es) have no text.")

    if source == "captions":
        if duration > 120 and (tail < 0.5 or density < 5 or share < 0.25):
            report.metrics["rejected_for"] = "coverage"
            report.reject(f"The captions cover too little of the video (text stops at {tail:.0%}, "
                          f"{density:.0f} words per minute).")
            return
    elif duration > 120 and share < 0.1:
        report.metrics["rejected_for"] = "coverage"
        report.reject(f"Only {_total(covered):.0f} s of the {_clock(duration)} recording have any text.")
        return
    if duration > 45:
        if tail < 0.8:
            report.warn(f"Text stops at {tail:.0%} of the video.")
        if density < 30:
            report.warn(f"Sparse text ({density:.0f} words per minute); check for missing speech.")


def _written(segments: list[Segment], heard: list[list[float]], cjk: bool) -> list[list[float]]:
    """The detected speech that the text accounts for.

    Each line may account for as much speech as its words could take, and only for speech inside
    its own time (timestamps are approximate, so a second on either side). Silence inside a line
    costs nothing: recognition often stretches a line across a pause.
    """
    used = []
    for seg in segments:
        allowance = max(8.0, _units(seg.text, cjk) * 1.5)
        for start, end in heard:
            low, high = max(start, seg.start - 1), min(end, seg.end + 1)
            if high <= low:
                continue
            take = min(high - low, allowance)
            used.append((low, low + take))
            allowance -= take
            if allowance <= 0:
                break
    return _merge(used)


def _against_speech(report: Report, segments: list[Segment], duration: float, speech: list, cjk: bool) -> None:
    """Audio is available: only stretches where speech was detected can be missing."""
    heard = _merge((max(0.0, s), min(e, duration)) for s, e in speech)
    missed = [span for span in _subtract(heard, _written(segments, heard, cjk)) if span[1] - span[0] >= 2]
    total, lost = _total(heard), _total(missed)
    report.metrics.update(coverage_evidence="speech detector on the audio", speech_seconds=round(total, 1),
                          uncovered_speech=[[round(s, 1), round(e, 1)] for s, e in missed])
    if lost >= 20 and lost > total * 0.6:
        report.metrics["rejected_for"] = "coverage"
        report.reject(f"Speech was detected for {total:.0f} s but {lost:.0f} s of it have no text.")
    # An absolute limit: clean recordings leave next to nothing uncovered, whatever their length.
    elif lost >= max(5.0, min(10.0, total * 0.15)):
        first = max(missed, key=lambda span: span[1] - span[0])[0]
        report.warn(f"About {lost:.0f} s of detected speech have no text (longest stretch from {_clock(first)}).")
    if duration > 60 and total < duration * 0.05:
        report.warn(f"Speech was detected in only {total:.0f} s of the recording; "
                    "check that nothing quieter was missed.")
