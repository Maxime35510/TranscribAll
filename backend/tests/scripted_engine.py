"""Stands in for Whisper inside a real child process. The audio file name says what goes wrong."""
import ctypes
import os
import time
from pathlib import Path

from transcriball.captions import Segment
from transcriball.errors import Cancelled, PipelineError


class ScriptedEngine:
    def __init__(self):
        self.on_event = lambda *event: None
        self.jobs = 0

    def transcribe(self, audio, *, model, device_preference, on_progress, should_cancel, **options):
        self.jobs += 1
        name = Path(audio).name
        device = "cpu" if device_preference == "cpu" else "cuda"
        self.on_event("placed", device)
        on_gpu_only = name.startswith("gpu-") and device != "cuda"
        if not on_gpu_only:
            if "crash" in name:
                os._exit(3)  # as a native abort: no exception, no clean-up
            if "hang" in name:
                time.sleep(1000)  # a native call that releases the interpreter and never returns
            if "freeze" in name:
                ctypes.PyDLL("kernel32").Sleep(1_000_000)  # holds the interpreter lock
        if "oom" in name:
            raise PipelineError("gpu_memory", "out of memory")
        if "slow" in name:
            while not should_cancel():
                time.sleep(0.01)
            raise Cancelled
        on_progress(0.5, "en")
        return {"segments": [Segment(0.0, 1.0, "hello")], "language": "en", "duration": 1.0, "warnings": [],
                "evidence": {"device": device, "pid": os.getpid(), "jobs": self.jobs}}
