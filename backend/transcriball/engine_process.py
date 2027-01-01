"""Speech recognition in a supervised child process.

Whisper runs native code (CTranslate2, CUDA). A crash or hang there would take the whole application
with it, so one child process does the recognition. It stays alive between videos, which keeps the
model loaded. The parent watches it and replaces it when it dies or stops responding.

Model downloads and the model list stay in the parent: they run no native inference.
"""
from __future__ import annotations

import importlib
import logging
import multiprocessing
import os
import queue
import signal
import threading
import time

from .errors import Cancelled, PipelineError, classify
from .whisper_engine import WhisperEngine, _note

log = logging.getLogger(__name__)

DEFAULT_ENGINE = "transcriball.whisper_engine:WhisperEngine"
BEAT_SECONDS = 1.0


# Child ------------------------------------------------------------------------------------------
class _Forward(logging.Handler):
    def __init__(self, send):
        super().__init__(logging.WARNING)
        self.send = send

    def emit(self, record):
        self.send(("log", record.levelno, f"{record.name}: {record.getMessage()}"[:2000]))


def _serve(connection, factory: str) -> None:
    """Entry point of the child process."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)  # Ctrl+C: the parent decides when to stop
    lock = threading.Lock()
    busy, cancel, jobs = threading.Event(), threading.Event(), queue.Queue()

    def send(message) -> None:
        with lock:
            try:
                connection.send(message)
            except (OSError, ValueError):
                os._exit(0)  # the parent is gone

    def receive() -> None:
        while True:
            try:
                message = connection.recv()
            except (EOFError, OSError):
                os._exit(0)  # never outlive the application, even during a native call
            if message[0] == "cancel":
                cancel.set()
            else:
                cancel.clear()
                jobs.put(message)

    def beat() -> None:
        while True:
            time.sleep(BEAT_SECONDS)
            if busy.is_set():  # nobody reads while idle, and a full pipe would block
                send(("alive",))

    logging.getLogger().addHandler(_Forward(lambda m: busy.is_set() and send(m)))
    module, name = factory.split(":")
    engine = getattr(importlib.import_module(module), name)()
    engine.on_event = lambda *event: send(event)
    threading.Thread(target=receive, daemon=True).start()
    threading.Thread(target=beat, daemon=True).start()

    while True:
        kind, *rest = jobs.get()
        if kind == "shutdown":
            return
        audio, options = rest
        busy.set()
        try:
            result = engine.transcribe(
                audio, on_progress=lambda value, language=None: send(("progress", value, language)),
                should_cancel=cancel.is_set, **options)
            reply = ("result", result)
        except Cancelled:
            reply = ("cancelled",)
        except PipelineError as exc:
            reply = ("error", exc.category, exc.detail)
        except Exception as exc:
            reply = ("error", classify(exc), f"{type(exc).__name__}: {exc}")
        busy.clear()
        send(reply)


# Parent -----------------------------------------------------------------------------------------
class _Lost(Exception):
    """The child crashed or stopped responding. ``device`` is where it was working, if it said."""

    def __init__(self, what: str, device: str | None):
        super().__init__(what)
        self.device = device


class SupervisedEngine(WhisperEngine):
    """Same interface as WhisperEngine; recognition happens in the child process.

    Time limits, in seconds: ``start`` until the first word from a new process, ``silence`` without a
    heartbeat (a frozen process), ``stall`` without any progress (a hung native call; generous,
    because one 30-second window of a large model on a slow CPU takes minutes), ``cancel`` for a
    cancelled job to stop by itself, ``idle`` before the process is closed to free its memory.
    """

    def __init__(self, factory: str = DEFAULT_ENGINE, *, start: float = 120, silence: float = 60,
                 stall: float = 900, cancel: float = 20, idle: float = 600):
        super().__init__()
        self.factory = factory
        self.limits = {"start": start, "silence": silence, "stall": stall, "cancel": cancel, "idle": idle}
        self.restarts = 0
        self.gpu_disabled: dict[str, str] = {}  # model -> why; kept here so a new process knows
        self._process = None
        self._connection = None
        self._closing = threading.Event()
        self._idle_timer: threading.Timer | None = None

    # Process lifetime ---------------------------------------------------------------------------
    def _start(self) -> None:
        if self._process is not None and self._process.is_alive():
            return
        self._kill()
        context = multiprocessing.get_context("spawn")
        self._connection, child = context.Pipe()
        self._process = context.Process(target=_serve, args=(child, self.factory), name="whisper-worker",
                                        daemon=True)
        self._process.start()
        child.close()
        self._fresh = True

    def _kill(self) -> None:
        process, connection = self._process, self._connection
        self._process = self._connection = None
        if process is not None:
            process.kill()
            process.join(5)
        if connection is not None:
            connection.close()

    def _stop_process(self) -> None:
        """Ask the idle child to leave, and make sure it has."""
        if self._process is not None and self._process.is_alive():
            try:
                self._connection.send(("shutdown",))
                self._process.join(5)
            except (OSError, ValueError):
                pass
        self._kill()

    def unload(self) -> None:
        with self._lock:
            self._stop_process()

    def close(self) -> None:
        """Stop for good. A job that is running ends as cancelled."""
        self._closing.set()
        if self._idle_timer:
            self._idle_timer.cancel()
        if self._lock.acquire(timeout=5):
            try:
                self._stop_process()
            finally:
                self._lock.release()
        else:  # a job is not letting go
            self._kill()

    def reset_gpu(self) -> None:
        """Let the GPU be tried again, in a new process."""
        self.gpu_disabled.clear()
        if self._lock.acquire(blocking=False):  # not while a job is running
            try:
                self._stop_process()
            finally:
                self._lock.release()

    def _unload_if_idle(self) -> None:
        if self._lock.acquire(blocking=False):
            try:
                self._stop_process()
            finally:
                self._lock.release()

    def status(self) -> dict:
        return {"running": bool(self._process and self._process.is_alive()), "restarts": self.restarts,
                "gpu_disabled": dict(self.gpu_disabled)}

    # Transcription ------------------------------------------------------------------------------
    def transcribe(self, audio: str, *, model: str, device_preference: str, on_progress, should_cancel,
                   **options) -> dict:
        with self._lock:
            if self._idle_timer:
                self._idle_timer.cancel()
            options = {"model": model, "device_preference": device_preference, **options}
            disabled = None if device_preference == "cpu" else self.gpu_disabled.get(model)
            if disabled:
                options["device_preference"] = "cpu"
            try:
                try:
                    result = self._attempt(audio, options, on_progress, should_cancel)
                    if disabled:
                        _note(result, f"Ran on the CPU: the GPU failed earlier with this model ({disabled}).")
                except _Lost as lost:
                    if lost.device == "cpu" or options["device_preference"] == "cpu":
                        raise PipelineError("engine_crashed", str(lost)) from lost
                    log.warning("%s; trying again on the CPU", lost)
                    self.gpu_disabled[model] = str(lost)
                    try:
                        result = self._attempt(audio, {**options, "device_preference": "cpu"}, on_progress,
                                               should_cancel)
                    except _Lost as again:
                        raise PipelineError("engine_crashed", f"{lost}; then on the CPU: {again}") from again
                    _note(result, f"The GPU attempt failed ({lost}); the CPU was used instead.")
                return result
            finally:
                if self.limits["idle"] and not self._closing.is_set():
                    self._idle_timer = threading.Timer(self.limits["idle"], self._unload_if_idle)
                    self._idle_timer.daemon = True
                    self._idle_timer.start()

    def _attempt(self, audio: str, options: dict, on_progress, should_cancel) -> dict:
        if self._closing.is_set() or should_cancel():
            raise Cancelled
        try:
            self._start()
            self._connection.send(("transcribe", audio, options))
        except (OSError, ValueError) as exc:
            self._kill()
            raise PipelineError("engine_crashed", f"The recognition process could not be started: {exc}") from exc
        now = time.monotonic()
        heard = progressed = now
        cancelled_at = None
        device = None
        while True:
            try:
                message = self._connection.recv() if self._connection.poll(0.1) else None
            except (EOFError, OSError):
                raise self._lost("crashed", device) from None
            now = time.monotonic()
            if message:
                heard, self._fresh = now, False
                kind, *data = message
                if kind == "result":
                    return data[0]
                if kind == "cancelled":
                    raise Cancelled
                if kind == "error":
                    raise PipelineError(*data)
                if kind == "log":
                    log.log(data[0], "worker: %s", data[1])
                    continue
                if kind != "alive":
                    progressed = now
                if kind == "progress":
                    on_progress(*data)
                elif kind == "placed":
                    device = data[0]
                elif kind == "gpu_failed":
                    self.gpu_disabled[data[0]] = data[1]
            elif not self._process.is_alive() and not self._connection.poll(0):
                raise self._lost("crashed", device)
            if self._closing.is_set():
                self._kill()
                raise Cancelled
            if should_cancel():
                if cancelled_at is None:
                    cancelled_at = now
                    try:
                        self._connection.send(("cancel",))
                    except (OSError, ValueError):
                        pass
                elif now - cancelled_at > self.limits["cancel"]:
                    self._kill()
                    self.restarts += 1
                    raise Cancelled
            if self._fresh:
                if now - heard > self.limits["start"]:
                    raise self._lost("did not start", device)
            elif now - heard > self.limits["silence"]:
                raise self._lost("froze", device)
            elif now - progressed > self.limits["stall"]:
                raise self._lost("made no progress and was stopped", device)

    def _lost(self, what: str, device: str | None) -> _Lost:
        if what == "crashed" and self._process is not None:
            self._process.join(2)
            what = f"crashed (exit code {self._process.exitcode})"
        self._kill()
        self.restarts += 1
        where = f" on the {'GPU' if device == 'cuda' else 'CPU'}" if device else ""
        return _Lost(f"the recognition process {what}{where}", device)
