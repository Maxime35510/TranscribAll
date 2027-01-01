"""Failure and recovery scenarios from Phase 2."""
import asyncio
import collections
import sqlite3
import threading

import numpy as np
import pytest

from fakes import video_id
from transcriball import hardware
from transcriball import pipeline as pipeline_module
from transcriball import whisper_engine
from transcriball.captions import Segment
from transcriball.errors import PipelineError
from transcriball.loudness import level_volume
from transcriball.youtube import VideoInfo, select_tracks


async def wait_for(condition, timeout=10):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


# Disk space ---------------------------------------------------------------------------------------
async def test_low_disk_space_stops_before_downloading_audio(harness, monkeypatch):
    harness.provider.add(video_id(0), manual=False)
    harness.pipeline.settings.min_free_disk_mb = 1024
    usage = collections.namedtuple("usage", "total used free")
    monkeypatch.setattr(pipeline_module.shutil, "disk_usage", lambda _: usage(10**12, 10**12, 5 * 2**20))
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    item = harness.item(batch)
    assert (item["error_category"], item["attempts"]) == ("disk_full", 1)
    assert not harness.provider.downloads


async def test_full_disk_while_saving_fails_the_video_cleanly(harness, monkeypatch):
    def full(**_):
        raise sqlite3.OperationalError("database or disk is full")

    monkeypatch.setattr(harness.db, "save_transcript", full)
    batch = harness.batch()
    await harness.drain()
    assert (harness.item(batch)["status"], harness.item(batch)["error_category"]) == ("failed", "disk_full")


async def test_item_without_a_worker_is_requeued(harness):
    batch = harness.batch()
    harness.pipeline.claim("metadata")  # claimed, then the worker vanishes
    assert harness.pipeline.sweep_orphans() == 1
    assert harness.item(batch)["status"] == "pending"
    await harness.drain()
    assert harness.item(batch)["status"] == "completed"


# Stale workers ------------------------------------------------------------------------------------
async def test_old_transcription_cannot_overwrite_a_newer_result(harness):
    """Cancel a running transcription, retry, and let the old worker finish late."""
    harness.provider.add(video_id(0), manual=False)
    release = threading.Event()
    original = harness.engine.transcribe
    calls = []

    def stubborn(audio, **options):
        calls.append(audio)
        if len(calls) == 1:  # ignores cancellation, like a model stuck in one long window
            release.wait(10)
            options["should_cancel"] = lambda: False
        return original(audio, **options)

    harness.engine.transcribe = stubborn
    batch = harness.batch(audio_authorized=True)
    await harness.pipeline.start()
    try:
        await wait_for(lambda: calls)
        item = harness.item(batch)
        harness.pipeline.cancel_item(item["id"])
        harness.pipeline.retry(item["id"])
        release.set()
        await wait_for(lambda: harness.item(batch)["status"] == "completed")
        await asyncio.sleep(0.1)
    finally:
        await harness.pipeline.stop()
    assert len(calls) == 2
    assert harness.db.one("SELECT COUNT(*) n FROM transcripts WHERE usable=1")["n"] == 1
    assert not list((harness.tmp_path / "temp").rglob("audio.*"))


async def test_completed_transcripts_survive_retries_and_new_batches(harness):
    first = harness.batch()
    await harness.drain()
    saved = harness.db.all("SELECT * FROM transcripts")
    harness.pipeline.retry(harness.item(first)["id"])
    harness.batch(force_fresh=True)
    await harness.drain()
    rows = harness.db.all("SELECT * FROM transcripts ORDER BY id")
    assert rows[0] == saved[0] and len(rows) > 1  # transcripts are only ever added


# Slow and rate-limited network --------------------------------------------------------------------
async def test_one_slow_video_does_not_block_the_others(harness):
    gate = threading.Event()
    original = harness.provider.fetch_metadata

    def slow(vid):
        if vid == video_id(0):
            gate.wait(10)
        return original(vid)

    harness.provider.fetch_metadata = slow
    batch = harness.batch(8)
    await harness.pipeline.start()
    try:
        await wait_for(lambda: sum(i["status"] == "completed" for i in harness.items(batch)) == 7)
        assert harness.item(batch)["status"] == "metadata"
        gate.set()
        await wait_for(lambda: harness.status(batch) == "completed")
    finally:
        await harness.pipeline.stop()


# Wrong language -----------------------------------------------------------------------------------
def test_requesting_captions_in_a_language_youtube_says_is_not_spoken_is_flagged():
    track = [{"ext": "json3", "url": "https://www.youtube.com/api/timedtext?v=x"}]
    info = VideoInfo("x", "t", language="en", manual={"de": track})
    assert "may be a translation" in select_tracks(info, "de")[0].note
    assert select_tracks(VideoInfo("x", "t", language="de", manual={"de": track}), "de")[0].note is None


class _StubModel:
    def __init__(self, detected, probability):
        self.answer = (detected, probability, [])

    def detect_language(self, samples, **_):
        return self.answer


def test_whisper_flags_a_wrong_manual_language():
    check = whisper_engine.WhisperEngine._check_language
    assert "sounds like 'fr'" in check(_StubModel("fr", 0.98), [0.0], "en", True)
    assert check(_StubModel("en", 0.98), [0.0], "en", True) is None
    assert check(_StubModel("fr", 0.45), [0.0], "en", True) is None  # too unsure to say


# Quiet speakers -----------------------------------------------------------------------------------
def _tone(seconds, level):
    return (level * np.sin(np.arange(int(seconds * 16000)) * 0.2)).astype(np.float32)


def _rms(samples):
    return float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))


def test_quiet_speech_is_brought_up_to_the_level_of_loud_speech():
    samples = np.concatenate([_tone(6, 0.2), _tone(8, 0.002), np.zeros(64000, dtype=np.float32)])
    level_volume(samples)
    assert samples.dtype == np.float32 and len(samples) == 18 * 16000
    loud, quiet = _rms(samples[16000:64000]), _rms(samples[9 * 16000:13 * 16000])
    assert 0.8 < quiet / loud < 1.25  # 40 dB apart before
    assert not samples[-16000:].any()  # silence stays silent


def test_background_sound_in_a_short_pause_is_not_raised_to_speech_level():
    samples = np.concatenate([_tone(3, 0.2), _tone(3, 0.01), _tone(3, 0.2)])
    level_volume(samples)
    speech, pause = _rms(samples[:48000]), _rms(samples[56000:88000])
    assert pause / speech < 0.08  # 0.05 as recorded


def test_levelling_limits_the_gain_and_never_clips():
    faint = _tone(2, 1e-5)
    assert _rms(level_volume(faint)) < 0.002
    assert np.abs(level_volume(_tone(2, 1.0))).max() <= 1.0
    assert len(level_volume(np.zeros(0, dtype=np.float32))) == 0


def test_an_unreadable_recording_is_not_blamed_on_the_gpu(monkeypatch):
    engine = whisper_engine.WhisperEngine()

    def broken(path):
        raise ValueError("Invalid data found when processing input")

    monkeypatch.setattr(engine, "_prepare", broken)
    with pytest.raises(PipelineError) as error:
        engine.transcribe("a.wav", model="base", language=None, vad=True, beam_size=1, device_preference="cuda",
                          on_progress=lambda *_: None, should_cancel=lambda: False)
    assert error.value.category == "audio_failed" and not engine._cuda_broken


# GPU failure --------------------------------------------------------------------------------------
def test_gpu_failure_falls_back_to_cpu_and_is_remembered(monkeypatch):
    monkeypatch.setattr(hardware, "detect", lambda: {})
    monkeypatch.setattr(hardware, "choose_device",
                        lambda model, preference, hw: ("cpu", "int8") if preference == "cpu" else ("cuda", "int8"))
    engine = whisper_engine.WhisperEngine()
    devices = []

    def run(audio, model, device, compute, *args):
        devices.append(device)
        if device == "cuda":
            raise RuntimeError("CUDA failed with error out of memory")
        return {"segments": [Segment(0, 1, "ok")], "warnings": [], "device": device}

    monkeypatch.setattr(engine, "_run", run)
    monkeypatch.setattr(engine, "_prepare", lambda path: np.zeros(16000, dtype=np.float32))
    options = dict(model="small", language=None, vad=True, beam_size=5, device_preference="auto",
                   on_progress=lambda *_: None, should_cancel=lambda: False)
    result = engine.transcribe("a.wav", **options)
    assert devices == ["cuda", "cpu"] and "CPU was used instead" in result["warnings"][0]
    engine.transcribe("a.wav", **options)
    assert devices[-1] == "cpu"  # no second failing GPU attempt


async def test_a_batch_waiting_in_line_does_not_count_the_wait_as_work(harness):
    first = harness.batch(videos=[video_id(0)])
    second = harness.batch(videos=[video_id(1)])
    elapsed = lambda batch: harness.db.one("SELECT active_seconds s FROM batches WHERE id=?", (batch,))["s"]

    assert harness.pipeline.claim("metadata")["batch_id"] == first
    harness.pipeline.count_active_time(2.0)
    assert (elapsed(first), elapsed(second)) == (2.0, 0)

    assert harness.pipeline.claim("metadata")["batch_id"] == second  # both being worked on
    harness.pipeline.count_active_time(1.0)
    assert (elapsed(first), elapsed(second)) == (3.0, 1.0)
