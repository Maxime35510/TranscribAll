"""P3: recognition in a child process that may crash, hang or freeze without harming the server."""
import os
import threading
import time

import psutil
import pytest

from fakes import video_id
from transcriball.engine_process import SupervisedEngine
from transcriball.errors import Cancelled, PipelineError

pytestmark = pytest.mark.skipif(os.name != "nt", reason="uses a Windows call to freeze the child")


@pytest.fixture
def engine():
    engine = SupervisedEngine("scripted_engine:ScriptedEngine", start=30, silence=3, stall=3, cancel=1, idle=0)
    engine.is_downloaded = lambda model: True
    engine.model_revision = lambda model: None
    yield engine
    engine.close()


def run(engine, name="ok.wav", device="auto", cancel=lambda: False, progress=None):
    seen = progress if progress is not None else []
    return engine.transcribe(name, model="small", language=None, vad=True, beam_size=5, preprocessing="level",
                             device_preference=device, on_progress=lambda *a: seen.append(a), should_cancel=cancel)


def test_p3_one_process_and_model_serve_several_jobs(engine):
    progress = []
    first = run(engine, progress=progress)
    second = run(engine)
    assert progress == [(0.5, "en")] and first["segments"][0].text == "hello"
    assert (first["evidence"]["pid"], 2) == (second["evidence"]["pid"], second["evidence"]["jobs"])
    assert first["evidence"]["pid"] != os.getpid()


@pytest.mark.parametrize("name,what", [("gpu-crash.wav", "crashed"), ("gpu-hang.wav", "made no progress"),
                                       ("gpu-freeze.wav", "froze")])
def test_p3_a_failure_on_the_gpu_is_repeated_on_the_cpu_and_remembered(engine, name, what):
    started = time.monotonic()
    result = run(engine, name)
    assert time.monotonic() - started < 20
    assert result["evidence"]["device"] == "cpu"
    assert any(what in note and "CPU was used" in note for note in result["info"])
    assert what in engine.status()["gpu_disabled"]["small"] and engine.status()["restarts"] == 1
    again = run(engine)
    assert again["evidence"]["device"] == "cpu" and any("failed earlier" in n for n in again["info"])
    engine.reset_gpu()
    assert run(engine)["evidence"]["device"] == "cuda"


def test_p3_a_crash_on_the_cpu_fails_that_job_only(engine):
    before = run(engine, device="cpu")["evidence"]["pid"]
    with pytest.raises(PipelineError) as error:
        run(engine, "crash.wav", device="cpu")
    assert error.value.category == "engine_crashed" and "exit code 3" in error.value.detail
    assert not psutil.pid_exists(before)
    assert run(engine, device="cpu")["evidence"]["pid"] != before


def test_p3_errors_reach_the_caller_and_keep_the_process(engine):
    pid = run(engine)["evidence"]["pid"]
    with pytest.raises(PipelineError) as error:
        run(engine, "oom.wav")
    assert error.value.category == "gpu_memory" and run(engine)["evidence"]["pid"] == pid


def cancel_after(seconds):
    event = threading.Event()
    threading.Timer(seconds, event.set).start()
    return event.is_set


def test_p3_cancellation_is_cooperative_and_then_forced(engine):
    pid = run(engine)["evidence"]["pid"]
    with pytest.raises(Cancelled):
        run(engine, "slow.wav", cancel=cancel_after(0.3))
    assert run(engine)["evidence"]["pid"] == pid
    started = time.monotonic()
    with pytest.raises(Cancelled):  # a native call does not look at the flag
        run(engine, "hang.wav", cancel=cancel_after(0.3))
    assert time.monotonic() - started < 2.9 and not psutil.pid_exists(pid)


def test_p3_closing_ends_a_running_job_and_the_process(engine):
    pid = run(engine)["evidence"]["pid"]
    threading.Timer(0.5, engine.close).start()
    with pytest.raises(Cancelled):
        run(engine, "hang.wav")
    assert not psutil.pid_exists(pid)


def test_p3_an_idle_process_is_closed(engine):
    engine.limits["idle"] = 0.3
    pid = run(engine)["evidence"]["pid"]
    deadline = time.monotonic() + 10
    while engine.status()["running"] and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not engine.status()["running"] and run(engine)["evidence"]["pid"] != pid


async def test_p3_the_queue_survives_a_crashing_recording(harness, engine):
    def download(vid, directory, on_progress, should_cancel):
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / ("crash.wav" if vid == video_id(0) else "ok.wav")
        path.write_bytes(b"audio")
        return path

    harness.provider.download_audio = download
    harness.pipeline.engine = engine
    for n in range(2):
        harness.provider.add(video_id(n), manual=False)
    batch = harness.batch(2, audio_authorized=True)
    await harness.drain()
    first, second = harness.items(batch)
    assert (first["status"], first["error_category"]) == ("failed", "engine_crashed")
    assert second["status"] == "completed" and harness.status(batch) == "completed"
    assert list(harness.pipeline.temp_dir.iterdir()) == []
