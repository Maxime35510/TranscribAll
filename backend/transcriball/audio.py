"""Incremental decoding of long recordings and the choice of where to cut them.

Decoding a recording in one piece needs memory in proportion to its length. Long recordings are
therefore decoded a little at a time and recognised in parts of about ten minutes. Parts are cut in
a pause when possible. A forced cut can change words even when no samples are lost.
"""
from __future__ import annotations

from collections.abc import Callable, Iterator

import numpy as np

from .errors import Cancelled

RATE = 16000
BLOCK_SECONDS = 20
CONTEXT_SECONDS = 10  # what the levelling looks at on either side of a part
PAUSE_SECONDS = 0.3


def probe_seconds(path: str) -> float | None:
    """The length the container states; None if it does not; 0 if the file cannot be opened."""
    import av

    try:
        with av.open(path, mode="r", metadata_errors="ignore") as container:
            if container.duration:
                return container.duration / av.time_base
            stream = container.streams.audio[0]
            return float(stream.duration * stream.time_base) if stream.duration else None
    except Exception:
        return 0.0  # decoding it will report what is wrong


def stream_blocks(path: str, should_cancel: Callable[[], bool] = lambda: False) -> Iterator[np.ndarray]:
    """Mono 16 kHz float32, a few seconds at a time, converted as faster_whisper.decode_audio does."""
    import av

    resampler = av.audio.resampler.AudioResampler(format="s16", layout="mono", rate=RATE)
    pending: list[np.ndarray] = []
    size = 0

    def frames():
        with av.open(path, mode="r", metadata_errors="ignore") as container:
            decoder = iter(container.decode(audio=0))
            while True:
                try:
                    frame = next(decoder)
                except StopIteration:
                    break
                except av.error.InvalidDataError:
                    continue
                frame.pts = None  # broken timestamps must not stop the resampler
                yield frame
        yield None  # flush

    for frame in frames():
        for out in resampler.resample(frame):
            array = out.to_ndarray().reshape(-1)
            pending.append(array)
            size += len(array)
        if size >= BLOCK_SECONDS * RATE or (frame is None and size):
            if should_cancel():
                raise Cancelled
            yield np.concatenate(pending).astype(np.float32) / 32768.0
            pending, size = [], 0


def quietest_point(window: np.ndarray) -> int:
    """The middle of the quietest stretch of PAUSE_SECONDS, the latest one if several are as quiet."""
    frame = RATE // 50
    count = len(window) // frame
    energy = np.square(window[:count * frame].astype(np.float64)).reshape(count, frame).mean(axis=1)
    width = max(int(PAUSE_SECONDS * RATE / frame), 1)
    if count <= width:
        return len(window) // 2
    smooth = np.convolve(energy, np.ones(width) / width, mode="valid")
    best = len(smooth) - 1 - int(np.argmin(smooth[::-1]))
    return (best + width // 2) * frame


def pause_in(window: np.ndarray, speech: list[tuple[int, int]] | None) -> int:
    """Where to cut within ``window``: the middle of the longest pause between the speech spans
    (in samples), or the quietest point if there is no pause or no speech information."""
    gaps = []
    if speech is not None:
        edges = [0, *(x for span in speech for x in span), len(window)]
        gaps = [(b - a, a, b) for a, b in zip(edges[::2], edges[1::2]) if b - a >= PAUSE_SECONDS * RATE]
    if not gaps:
        return quietest_point(window)
    _, start, end = max(gaps, key=lambda g: (g[0], g[1]))
    return (start + end) // 2


def split_parts(blocks: Iterator[np.ndarray], part_seconds: float, search_seconds: float,
                find_cut: Callable[[np.ndarray], int]) -> Iterator[tuple[int, np.ndarray, np.ndarray, np.ndarray]]:
    """(offset in samples, part, audio just before it, audio just after it), in order.

    The parts join to exactly the input. Each but the last ends where ``find_cut`` chose, within the
    final ``search_seconds`` of ``part_seconds``.
    """
    part, search, context = (int(s * RATE) for s in (part_seconds, search_seconds, CONTEXT_SECONDS))
    held: list[np.ndarray] = []
    size, offset = 0, 0
    before = np.zeros(0, dtype=np.float32)
    for block in blocks:
        held.append(block)
        size += len(block)
        while size > part + max(search, context):
            buffer = np.concatenate(held)
            start = part - search
            cut = start + min(max(find_cut(buffer[start:part]), 1), search)
            yield offset, buffer[:cut], before, buffer[cut:cut + context]
            before = buffer[max(cut - context, 0):cut].copy()
            held = [buffer[cut:].copy()]
            size, offset = len(held[0]), offset + cut
            del buffer
    if size:
        yield offset, np.concatenate(held), before, np.zeros(0, dtype=np.float32)
