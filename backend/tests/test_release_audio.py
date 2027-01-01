import numpy as np
import pytest

from test_phase4b_long import RATE, bursts, engine_with, transcribe, write_wav
from transcriball import audio
from transcriball.captions import Segment
from transcriball.errors import PipelineError


@pytest.mark.parametrize("preprocessing", ["level", "none"])
def test_short_metadata_cannot_defeat_sample_limit(tmp_path, monkeypatch, preprocessing):
    path = tmp_path / "short.wav"
    write_wav(path, bursts(3))
    seen = []
    engine = engine_with(monkeypatch, seen)
    monkeypatch.setattr(audio, "probe_seconds", lambda _: 0.5)
    with pytest.raises(PipelineError) as error:
        transcribe(engine, path, max_seconds=1, preprocessing=preprocessing)
    assert error.value.category == "too_long" and not seen
    assert transcribe(engine, path, max_seconds=3, preprocessing=preprocessing)["duration"] == 3


def test_short_path_switches_to_bounded_parts_across_continuous_speech(monkeypatch):
    engine = engine_with(monkeypatch, [])
    monkeypatch.setattr(audio, "probe_seconds", lambda _: 0.5)
    samples = bursts(200, every=300, quiet=0)
    consumed = []
    heard = []

    def blocks(*args):
        for i in range(200):
            consumed.append(i)
            yield samples[i * RATE:(i + 1) * RATE]

    def continuous(part, **kwargs):
        if not heard:
            assert len(consumed) < 85  # inference began before the rest was decoded
        heard.append(part.copy())
        length = len(part) / RATE
        return {"language": "fr", "segments": [Segment(-0.02, length + 0.08, f"word {len(heard)}")],
                "speech": [[-1, length + 1]], "warnings": []}

    monkeypatch.setattr(audio, "stream_blocks", blocks)
    monkeypatch.setattr(engine, "_recognise", continuous)
    result = transcribe(engine, "dummy", preprocessing="none")
    assert np.array_equal(np.concatenate(heard), samples)
    assert len(heard) >= 3
    edges = np.cumsum([0, *map(len, heard)]) / RATE
    assert result["speech"] == [list(pair) for pair in zip(edges, edges[1:])]
    assert [(s.start, s.end, s.text) for s in result["segments"]] == [
        (a, b, f"word {n}") for n, (a, b) in enumerate(zip(edges, edges[1:]), 1)]
