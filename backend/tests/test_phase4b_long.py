"""P4: long recordings are decoded a part at a time, within explicit budgets."""
import wave

import numpy as np
import pytest

from transcriball import audio, whisper_engine
from transcriball.captions import Segment
from transcriball.errors import Cancelled, PipelineError

RATE = audio.RATE


def write_wav(path, samples):
    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes((samples * 32767).astype(np.int16).tobytes())


def bursts(seconds, every=10, quiet=1.0):
    """A tone with a pause of ``quiet`` seconds at the end of every ``every`` seconds."""
    t = np.arange(seconds * RATE)
    tone = (0.2 * np.sin(t * 0.2)).astype(np.float32)
    tone[(t / RATE) % every >= every - quiet] = 0
    return tone


def test_p4_streamed_decoding_equals_whole_file_decoding(tmp_path):
    from faster_whisper.audio import decode_audio

    rng = np.random.default_rng(1)
    write_wav(tmp_path / "a.wav", (rng.random(95 * RATE) - 0.5).astype(np.float32) * 0.5)
    streamed = np.concatenate(list(audio.stream_blocks(str(tmp_path / "a.wav"))))
    assert np.array_equal(streamed, decode_audio(str(tmp_path / "a.wav")))
    assert audio.probe_seconds(str(tmp_path / "a.wav")) == pytest.approx(95, abs=0.1)
    assert audio.probe_seconds(str(tmp_path / "missing.wav")) == 0.0


def test_p4_parts_join_to_the_input_and_are_cut_in_pauses():
    samples = bursts(200, every=7)
    blocks = (samples[i:i + 3 * RATE] for i in range(0, len(samples), 3 * RATE))
    parts = list(audio.split_parts(blocks, 60, 20, lambda w: audio.pause_in(w, None)))
    assert np.array_equal(np.concatenate([p for _, p, _, _ in parts]), samples)
    assert [o for o, _, _, _ in parts] == list(np.cumsum([0] + [len(p) for _, p, _, _ in parts[:-1]]))
    assert len(parts) == 4 and all(40 <= len(p) / RATE <= 60 for _, p, _, _ in parts[:-1])
    for offset, part, before, after in parts[1:]:
        assert samples[offset] == 0 and (offset / RATE) % 7 >= 6  # inside a pause
        assert np.array_equal(before, samples[offset - len(before):offset]) and len(before) == 10 * RATE


def test_p4_without_any_pause_the_quietest_point_is_used():
    samples = bursts(30, every=100)
    samples[int(25.0 * RATE):int(25.5 * RATE)] *= 0.01
    assert 25.0 * RATE <= audio.pause_in(samples, [(0, len(samples))]) <= 25.5 * RATE
    assert audio.pause_in(samples, [(0, 5 * RATE), (9 * RATE, len(samples))]) == 7 * RATE


def engine_with(monkeypatch, seen, language="en", probability=0.9):
    """A real engine with recognition replaced: one segment per ten seconds, numbered by position."""
    engine = whisper_engine.WhisperEngine()
    monkeypatch.setattr(whisper_engine, "LONG_SECONDS", 60)
    monkeypatch.setattr(whisper_engine, "PART_SECONDS", 60)
    monkeypatch.setattr(whisper_engine, "SEARCH_SECONDS", 20)
    monkeypatch.setattr(whisper_engine.hardware, "detect", lambda: {})
    monkeypatch.setattr(whisper_engine.hardware, "choose_device", lambda *a: ("cpu", "int8"))
    monkeypatch.setattr(engine, "_speech_spans", lambda samples: [[0.0, len(samples) / RATE]])

    def run(samples, model, device, compute, wanted, vad, beam, on_progress, should_cancel):
        seen.append((len(samples) / RATE, wanted))
        if should_cancel():
            raise Cancelled
        on_progress(0.5, wanted or language)
        return {"segments": [Segment(1.0, 5.0, f"part {len(seen)}")], "warnings": [], "language": wanted or language,
                "duration": len(samples) / RATE, "device": device, "compute_type": compute,
                "evidence": {"language_probability": probability, "skipped_as_silence_seconds": 2.0}}

    monkeypatch.setattr(engine, "_run", run)
    return engine


def transcribe(engine, path, **options):
    settings = dict(model="small", language=None, vad=True, beam_size=5, device_preference="cpu",
                    on_progress=lambda *a: None, should_cancel=lambda: False)
    return engine.transcribe(str(path), **{**settings, **options})


def test_p4_a_long_recording_has_absolute_times_one_language_and_whole_length(tmp_path, monkeypatch):
    write_wav(tmp_path / "long.wav", bursts(200))
    seen, progress = [], []
    engine = engine_with(monkeypatch, seen)
    result = transcribe(engine, tmp_path / "long.wav", on_progress=lambda v, lang=None: progress.append(v))
    assert len(seen) == 4 and [w for _, w in seen] == [None, "en", "en", "en"]
    offsets = np.cumsum([0.0] + [s for s, _ in seen[:-1]])
    assert [s.start for s in result["segments"]] == pytest.approx([o + 1.0 for o in offsets])
    assert result["duration"] == pytest.approx(200, abs=0.1) and result["language"] == "en"
    assert progress == sorted(progress) and 0.7 < progress[-1] <= 0.99
    assert result["evidence"]["parts"] == 4 and result["evidence"]["skipped_as_silence_seconds"] == 8.0
    assert result["speech"][-1][1] == pytest.approx(200, abs=0.1)


def test_p4_an_uncertain_first_part_does_not_fix_the_language(tmp_path, monkeypatch):
    write_wav(tmp_path / "long.wav", bursts(200))
    seen = []
    transcribe(engine_with(monkeypatch, seen, probability=0.3), tmp_path / "long.wav")
    assert [w for _, w in seen] == [None] * len(seen)


def test_p4_the_length_limit_is_enforced_before_and_during_decoding(tmp_path, monkeypatch):
    write_wav(tmp_path / "long.wav", bursts(200))
    seen = []
    engine = engine_with(monkeypatch, seen)
    with pytest.raises(PipelineError) as error:
        transcribe(engine, tmp_path / "long.wav", max_seconds=150)
    assert error.value.category == "too_long" and seen == []
    monkeypatch.setattr(whisper_engine.audio, "probe_seconds", lambda path: None)  # the container is silent
    with pytest.raises(PipelineError) as error:
        transcribe(engine, tmp_path / "long.wav", max_seconds=150)
    assert error.value.category == "too_long"


def test_p4_cancelling_stops_the_decoding_between_blocks(tmp_path, monkeypatch):
    write_wav(tmp_path / "long.wav", bursts(200))
    seen = []
    engine = engine_with(monkeypatch, seen)
    with pytest.raises(Cancelled):
        transcribe(engine, tmp_path / "long.wav", should_cancel=lambda: len(seen) >= 1)
    assert len(seen) == 1


async def test_p4_a_video_over_the_limit_is_not_downloaded(harness):
    harness.provider.add("vid00000000", manual=False, duration=5 * 3600)
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    item = harness.item(batch)
    assert (item["status"], item["error_category"]) == ("failed", "too_long") and harness.provider.downloads == []


async def test_p4_the_disk_budget_grows_with_the_recording(harness, monkeypatch):
    harness.pipeline.settings = harness.pipeline.settings.model_copy(update={"min_free_disk_mb": 100})
    usage = type("Usage", (), {"free": 300 * 2**20})
    monkeypatch.setattr("transcriball.pipeline.shutil.disk_usage", lambda path: usage)
    harness.provider.add("vid00000000", manual=False, duration=3 * 3600)
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    assert harness.item(batch)["error_category"] == "disk_full" and harness.provider.downloads == []
