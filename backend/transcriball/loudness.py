"""Even out the volume before Whisper hears the audio.

Whisper scales its input to the loudest moment of the whole recording, so speech far below that
(a guest away from the microphone) is treated as silence and left out without any warning.

Gain cannot separate voices from music or from other voices. Where nothing stands out from the
background noise it is therefore not raised beyond what the clearest speech needs, peaks keep
headroom instead of being cut off, and the levelling can be switched off per retry.
"""
from __future__ import annotations

import numpy as np

BLOCK = 8000           # half a second at 16 kHz
FRAME = 512            # 32 ms, short enough to fall between words
REACH = 4              # the gain follows the loudest half second within two seconds either side
FLOOR_REACH = 20       # the noise floor is the quietest stretch within ten seconds either side
STANDS_OUT = 3.0       # about 10 dB above the noise floor, or it is treated as background
TARGET = 0.1           # -20 dBFS
MAX_GAIN = 60.0        # +36 dB
PEAK = 0.95            # levelled peaks are aimed below full scale
KNEE = 0.8             # what still exceeds this is compressed smoothly towards CEILING
CEILING = 0.99
CHUNK = BLOCK * 120    # work a minute at a time: a two-hour file needs no second copy


def _spread(values: np.ndarray, reach: int, combine) -> np.ndarray:
    """``combine`` (np.maximum or np.minimum) over each value and ``reach`` neighbours either side."""
    result = values.copy()
    for shift in range(1, min(reach, len(values) - 1) + 1):
        result[shift:] = combine(result[shift:], values[:-shift])
        result[:-shift] = combine(result[:-shift], values[shift:])
    return result


def _measure(samples: np.ndarray, count: int):
    """Loudness, noise floor and typical peak of every block."""
    rms, floor, peak = (np.zeros(count) for _ in range(3))
    for i in range(count):
        block = samples[i * BLOCK:(i + 1) * BLOCK]
        # The eight largest samples are cut off first, so that one click does not hold back seconds of speech.
        magnitude = np.abs(block).astype(np.float64)
        rank = max(len(magnitude) - 9, 0)
        peak[i] = np.partition(magnitude, rank)[rank]
        square = np.square(np.minimum(magnitude, peak[i]))
        rms[i] = np.sqrt(square.mean())
        whole = len(square) // FRAME
        frames = square[:whole * FRAME].reshape(whole, FRAME).mean(axis=1) if whole else square.mean(keepdims=True)
        floor[i] = np.sqrt(np.percentile(frames, 10))
    return rms, floor, peak


def level_volume(samples: np.ndarray) -> np.ndarray:
    """Adjust ``samples`` (mono float32) in place and return it.

    The gain follows the loudest speech nearby, so that voices in the background are not raised to
    the level of the speaker during a pause. A shorter reach made noisy speech much worse.
    """
    count = -(-len(samples) // BLOCK)
    if count == 0:
        return samples
    rms, floor, peak = _measure(samples, count)
    around = _spread(rms, REACH, np.maximum)
    stands_out = around > STANDS_OUT * _spread(floor, FLOOR_REACH, np.minimum)
    # Where nothing stands out: no more gain than the clearest speech of the recording gets.
    if stands_out.any():
        clear = float(np.percentile(around[stands_out], 95))
        background = TARGET / max(clear, TARGET / MAX_GAIN)
    else:
        background = 1.0
    gains = TARGET / np.maximum(around, TARGET / MAX_GAIN)
    gains = np.where(stands_out, gains, np.minimum(gains, max(background, 1.0)))
    gains = np.minimum(gains, PEAK / np.maximum(_spread(peak, 1, np.maximum), PEAK / MAX_GAIN))
    centres = np.arange(count) * BLOCK + BLOCK / 2
    for start in range(0, len(samples), CHUNK):
        part = samples[start:start + CHUNK]
        part *= np.interp(np.arange(start, start + len(part)), centres, gains).astype(np.float32)
        _limit(part)
    return samples


def _limit(part: np.ndarray) -> None:
    """Compress anything above the knee into the room that is left, keeping the wave's shape."""
    over = np.abs(part) > KNEE
    if over.any():
        values = part[over]
        room = CEILING - KNEE
        part[over] = np.sign(values) * (KNEE + room * np.tanh((np.abs(values) - KNEE) / room))
