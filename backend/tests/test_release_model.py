import shutil

import faster_whisper
import pytest

from test_audit_models import snapshot
from test_phase4b_long import bursts, engine_with, transcribe, write_wav
from transcriball import whisper_engine
from transcriball.errors import PipelineError


def test_warm_inference_reports_loaded_revision_and_reloads_on_repair(snapshot, monkeypatch):
    engine = whisper_engine.WhisperEngine()
    first = snapshot.folder
    second = first.with_name("revision2")
    shutil.copytree(first, second)
    active = [first]
    monkeypatch.setattr(whisper_engine, "_inspect", lambda _: (active[0], []))
    monkeypatch.setattr(whisper_engine.hardware, "detect", lambda: {"cores": 1})
    monkeypatch.setattr(faster_whisper, "WhisperModel", lambda *a, **k: object())
    load = lambda: engine._load("base", "cpu", "int8")
    original = load()
    assert load() is original
    fingerprint = engine.model_fingerprint("base")

    def run(*args):
        assert load() is original
        active[0] = second  # the Hub reference changes during inference
        return {"warnings": []}

    monkeypatch.setattr(engine, "_run", run)
    monkeypatch.setattr(engine, "_place", lambda *a: ("cpu", "int8", None))
    monkeypatch.setattr(engine, "_speech_spans", lambda _: [])
    result = engine._recognise(None, model="base", preference="cpu", language=None, vad=True,
                               beam_size=1, on_progress=None, should_cancel=None, preprocessing="level")
    assert result["evidence"]["model_revision"] == first.name
    assert result["evidence"]["model_fingerprint"] == fingerprint != engine.model_fingerprint("base")
    newer = load()
    assert newer is not original and load() is newer
    assert engine._loaded_revision == second.name
    (second / "model.bin").write_bytes(b"new local weights")
    assert load() is not newer
    engine.unload()
    assert engine._loaded_revision is None and engine._loaded_fingerprint is None


def test_recording_cannot_merge_different_weights(tmp_path, monkeypatch):
    path = tmp_path / "speech.wav"
    write_wav(path, bursts(120))
    engine = engine_with(monkeypatch, [])
    revisions = iter(("A", "B"))
    recognise = engine._recognise

    def changed(*args, **kwargs):
        result = recognise(*args, **kwargs)
        result["evidence"]["model_fingerprint"] = next(revisions)
        return result

    monkeypatch.setattr(engine, "_recognise", changed)
    with pytest.raises(PipelineError, match="changed between parts"):
        transcribe(engine, path)


async def test_caption_work_does_not_load_the_model_runtime(harness):
    harness.engine.model_revision = lambda _: pytest.fail("unnecessary model inspection")
    batch = harness.batch()
    await harness.drain()
    again = harness.batch()
    await harness.drain()
    assert harness.item(batch)["status"] == "completed" and harness.item(again)["cached"]


async def test_warm_cache_uses_fingerprint_from_actual_job(harness):
    harness.provider.add("vid00000000", manual=False)
    run = harness.engine.transcribe
    fingerprint = ["a:1"]
    harness.engine.model_fingerprint = lambda _: fingerprint[0]

    def recognise(*args, **kwargs):
        return {**run(*args, **kwargs), "evidence": {"model_revision": "a", "model_fingerprint": fingerprint[0]}}

    harness.engine.transcribe = recognise
    for identity, cached in [("a:1", False), ("a:1", True), ("a:2", False), ("a:2", True)]:
        fingerprint[0] = identity
        batch = harness.batch(audio_authorized=True)
        await harness.drain()
        assert harness.item(batch)["cached"] == cached
    assert len(harness.engine.calls) == 2


async def test_missing_model_identity_does_not_match_a_missing_cache_stamp(harness):
    harness.provider.add("vid00000000", manual=False)
    harness.engine.model_fingerprint = lambda _: None
    for _ in range(2):
        batch = harness.batch(audio_authorized=True)
        await harness.drain()
        assert not harness.item(batch)["cached"]
    assert len(harness.engine.calls) == 2
