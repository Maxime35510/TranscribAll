"""Staged, bounded processing queue backed by SQLite.

All database transitions run on the event loop. Blocking work (yt-dlp, Whisper) runs in threads.
Every claim or user action bumps items.run_id, so a stale worker can never overwrite a newer state.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import shutil
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from functools import partial
from pathlib import Path

from .annotations import is_annotation
from .captions import base_language, clean_line, clean_segments, parse_captions, to_text
from .db import ACTIVE, QUEUED, TERMINAL, Database, marks
from .errors import AUDIO_RETRY_CATEGORIES, CATEGORIES, Cancelled, PipelineError, classify
from .quality import assess, check_timing
from .redact import redact
from .stats import compute_stats, estimate_remaining
from .youtube import original_language, select_tracks

log = logging.getLogger(__name__)

# stage -> (status it takes work from, status while working)
STAGES = {
    "metadata": ("pending", "metadata"),
    "captions": ("caption_queued", "captions"),
    "download": ("audio_queued", "downloading"),
    "whisper": ("transcribe_queued", "transcribing"),
}
MAX_WORKERS = {"metadata": 4, "captions": 4, "download": 2, "whisper": 1}  # one GPU/CPU model job
BACKLOG_LIMITS = {"metadata": ("caption_queued", 10), "download": ("transcribe_queued", 2)}
MAX_INTERRUPTS = 5
MAX_CAPTION_FETCHES = 6  # per video, across tracks and formats
STOP_CATEGORIES = ("rate_limited", "bot_check", "restricted")  # no other track is tried after these
RATE_LIMIT_PAUSE_AFTER = 4
RECOVERY_SUCCESSES = 5
MIN_REQUEST_INTERVAL = 0.5  # seconds between requests, whatever the setting says
# Temporary audio files kept at once, paused batches included. Beyond that a paused video's file is
# deleted and downloaded again when its batch is resumed.
MAX_HELD_AUDIO = 6
AUDIO_MB_PER_MINUTE = 2  # disk budgeted for a download, about twice what audio-only streams need
STOP_WAIT_SECONDS = 10  # how long a shutdown waits for a thread that may still have a file open
SWEEP_TEMP_EVERY = 30
RUN_DIRECTORY = re.compile(r"\d+-\d+")  # temporary audio of one run: <item_id>-<run_id>
IN_PROGRESS = (*ACTIVE, *(s for s in QUEUED if s != "pending"))  # a run that has started


def settings_key(config: dict) -> str:
    """What makes two audio transcriptions of a video interchangeable, besides model and language.

    level2: the second version of the levelling.
    """
    audio = "level2" if config["preprocessing"] == "level" else "none"
    return (f"beam={config['beam']};vad={int(config['vad'])};audio={audio};"
            f"rev={config.get('revision') or '-'}")


class ActionError(ValueError):
    pass


class _StaleRun(Exception):
    """Rolls back a result that a newer run has made obsolete."""


class _Held(Exception):
    """The batch was paused before a request could be sent."""


class RateGate:
    """Spaces out YouTube requests and backs off when rate limited."""

    def __init__(self, cooldown_base: float = 60):
        self.cooldown_base = cooldown_base
        self.cooldown_until = 0.0
        self.hits = 0
        self._good = 0
        self._limited_at = 0.0
        self._next = 0.0
        self._lock = asyncio.Lock()

    async def wait(self, interval: float, abort=None) -> bool:
        """Wait for a request slot. False if abort() became true first; no slot is used then."""
        while not (abort and abort()):
            async with self._lock:
                now = time.monotonic()
                delay = max(self._next, self.cooldown_until) - now
                if delay <= 0:
                    self._next = now + interval
                    return True
            await asyncio.sleep(min(delay, 0.2))
        return False

    def rate_limited(self) -> int:
        now = time.monotonic()
        self._good, self._limited_at = 0, now
        if now >= self.cooldown_until:  # concurrent failures count once per cool-down
            self.hits += 1
            self.cooldown_until = now + min(self.cooldown_base * 2 ** (self.hits - 1), 900)
        return self.hits

    def succeeded(self, started: float) -> None:
        """A request worked. One sent before the last limit says nothing; several sent after it
        take back one step of the back-off, never all of it at once."""
        if not self.hits or started <= self._limited_at:
            return
        self._good += 1
        if self._good >= RECOVERY_SUCCESSES:
            self.hits, self._good = self.hits - 1, 0

    def remaining(self) -> int:
        return max(0, round(self.cooldown_until - time.monotonic()))


class ChangeHub:
    """Collects changed ids; the API broadcasts them in throttled groups."""

    def __init__(self) -> None:
        self.items: set[int] = set()
        self.batches: set[int] = set()

    def mark(self, batch_id: int, item_id: int | None = None) -> None:
        self.batches.add(batch_id)
        if item_id is not None:
            self.items.add(item_id)

    def drain(self) -> tuple[set[int], set[int]]:
        changed = self.batches, self.items
        self.batches, self.items = set(), set()
        return changed


class Pipeline:
    def __init__(self, db: Database, provider, engine, temp_dir: Path, *, idle_seconds: float = 0.25,
                 cooldown_base: float = 60, min_interval: float = MIN_REQUEST_INTERVAL):
        self.db = db
        self.provider = provider
        self.engine = engine
        self.temp_dir = Path(temp_dir)
        self.idle_seconds = idle_seconds
        self.min_interval = min_interval
        self.settings = db.load_settings()
        self.export_ready = asyncio.Event()
        self.export_queue = asyncio.Semaphore(1)
        self.hub = ChangeHub()
        self.gate = RateGate(cooldown_base)
        # Both are owned by one run of one item: (item_id, run_id). A newer run never sees them.
        self._context: dict[int, dict] = {}  # item_id -> {"run": run_id, ...handed to the next stage}
        self._cancels: dict[tuple[int, int], threading.Event] = {}
        self._tasks: list[asyncio.Task] = []
        self._whisper_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="whisper")
        self._stopping = False

    # Lifecycle ----------------------------------------------------------------------------------
    async def start(self) -> None:
        self.recover()
        for stage, count in MAX_WORKERS.items():
            self._tasks += [asyncio.create_task(self._worker(stage, i)) for i in range(count)]
        self._tasks.append(asyncio.create_task(self._ticker()))

    async def stop(self) -> None:
        self._stopping = True
        for event in self._cancels.values():
            event.set()
        for task in self._tasks:
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks = []
        self._whisper_pool.shutdown(wait=False, cancel_futures=True)
        # A clean shutdown is not a crash: return in-flight work without counting it.
        self.db.execute(f"UPDATE items SET status='pending', progress=NULL, run_id=run_id+1 "
                        f"WHERE status IN ({marks(ACTIVE)})", ACTIVE)

    def recover(self) -> None:
        """Return interrupted work to the queue. Completed work is never touched."""
        unfinished = ("metadata", "captions", "downloading", "transcribing",
                      "caption_queued", "audio_queued", "transcribe_queued")
        now = time.time()
        with self.db.transaction():
            rows = self.db.all(f"SELECT * FROM items WHERE status IN ({marks(unfinished)})", unfinished)
            for row in rows:
                interrupts = row["interrupts"] + (row["status"] == "transcribing")
                if interrupts >= MAX_INTERRUPTS:
                    self.db.execute(
                        "UPDATE items SET status='failed', error_category='interrupted', progress=NULL,"
                        " interrupts=?, run_id=run_id+1, updated_at=? WHERE id=?", (interrupts, now, row["id"]))
                else:
                    self.db.execute(
                        "UPDATE items SET status='pending', progress=NULL, interrupts=?, run_id=run_id+1,"
                        " updated_at=? WHERE id=?", (interrupts, now, row["id"]))
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        for batch in self.db.all("SELECT id FROM batches WHERE status IN ('running','paused')"):
            self._check_batch(batch["id"])

    async def _ticker(self) -> None:
        last = swept = time.monotonic()
        while True:
            await asyncio.sleep(1)
            now = time.monotonic()
            elapsed, last = min(now - last, 5.0), now  # ignore time spent asleep/hibernating
            self._maintain(self.sweep_orphans)
            self._maintain(self._reconcile_batches)
            if now - swept >= SWEEP_TEMP_EVERY:
                swept = now
                self._maintain(self.sweep_temp)
            self._maintain(self.count_active_time, elapsed)

    @staticmethod
    def _maintain(operation, *args) -> None:
        """A failed write must neither end the timer nor suppress other maintenance."""
        try:
            operation(*args)
        except Exception:
            log.exception("Maintenance failed in %s", getattr(operation, "__name__", "background task"))

    def _reconcile_batches(self) -> None:
        # A stage may have committed its result just before storage stopped accepting writes.
        for batch in self.db.all(
                "SELECT id FROM batches b WHERE status IN ('running','paused') AND NOT EXISTS ("
                f"SELECT 1 FROM items i WHERE i.batch_id=b.id AND i.status NOT IN ({marks(TERMINAL)}))",
                TERMINAL):
            self._maintain(self._check_batch, batch["id"])

    def count_active_time(self, seconds: float) -> None:
        """Add a tick to what each unfinished batch has been doing: working, paused, waiting its
        turn behind another batch, waiting to retry, or held by a rate-limit cool-down."""
        now, cooling = time.time(), self.gate.remaining() > 0
        rows = self.db.all(
            f"SELECT b.id, b.status, SUM(i.status IN ({marks(ACTIVE)})) active,"
            " SUM(i.status='transcribing') recognising,"
            f" SUM(i.status NOT IN ({marks(TERMINAL)}) AND NOT (i.status='pending' AND"
            " COALESCE(i.next_retry_at, 0)>?)) ready,"
            f" SUM(i.status NOT IN ({marks(TERMINAL)})) unfinished "
            "FROM batches b JOIN items i ON i.batch_id=b.id WHERE b.status IN ('running','paused') GROUP BY b.id",
            (*ACTIVE, *TERMINAL, now, *TERMINAL))
        busy = any(r["active"] for r in rows)
        for row in rows:
            if not row["unfinished"]:
                continue
            if row["status"] == "paused":
                column = "paused_seconds"
            elif cooling and not row["recognising"]:
                column = "cooldown_wait_seconds"
            elif row["active"]:
                column = "active_seconds"
            elif not row["ready"]:
                column = "retry_seconds"
            elif busy:
                column = "queued_seconds"
            else:  # between two stages
                column = "active_seconds"
            self.db.execute(f"UPDATE batches SET {column}={column}+? WHERE id=?", (seconds, row["id"]))
            self.hub.mark(row["id"])

    def sweep_orphans(self) -> int:
        """Requeue items marked as processing that no worker owns.

        This happens if recording a result or failure itself failed, for example on a full disk.
        """
        rows = self.db.all(f"SELECT id, batch_id, run_id FROM items WHERE status IN ({marks(ACTIVE)})", ACTIVE)
        orphans = [r for r in rows if (r["id"], r["run_id"]) not in self._cancels]
        for row in orphans:
            now = time.time()
            # Wait before trying again: whatever stopped the bookkeeping may still be there.
            changed = self.db.execute(
                "UPDATE items SET status='pending', progress=NULL, run_id=run_id+1, updated_at=?, "
                f"next_retry_at=? WHERE id=? AND run_id=? AND status IN ({marks(ACTIVE)})",
                (now, now + self.settings.retry_base_seconds, row["id"], row["run_id"], *ACTIVE))
            if not changed.rowcount:
                continue
            self._discard(row["id"], row["run_id"])
            self.hub.mark(row["batch_id"], row["id"])
        return len(orphans)

    def sweep_temp(self) -> int:
        """Delete run directories that no run owns any more, such as one whose file was still open."""
        owned = {Path(c["audio"]).parent.name for c in self._context.values() if c.get("audio")}
        owned |= {f"{item_id}-{run_id}" for item_id, run_id in self._cancels}
        removed = 0
        if self.temp_dir.is_dir():
            for path in self.temp_dir.iterdir():
                if path.is_dir() and RUN_DIRECTORY.fullmatch(path.name) and path.name not in owned:
                    shutil.rmtree(path, ignore_errors=True)
                    removed += 1
        return removed

    # Queue --------------------------------------------------------------------------------------
    def _limit(self, stage: str) -> int:
        return {"metadata": self.settings.metadata_workers, "captions": self.settings.caption_workers,
                "download": self.settings.download_workers, "whisper": 1}[stage]

    def claim(self, stage: str) -> dict | None:
        source, active = STAGES[stage]
        with self.db.transaction():
            if stage in BACKLOG_LIMITS:
                status, limit = BACKLOG_LIMITS[stage]
                waiting = self.db.one(
                    "SELECT COUNT(*) n FROM items i JOIN batches b ON b.id=i.batch_id "
                    "WHERE i.status=? AND b.status='running'", (status,))["n"]
                if waiting >= limit:
                    return None
            # Never work on the same video twice at once; the second copy will hit the cache. A new run
            # also waits for a copy that is between two stages. Later stages do not, or two copies
            # that both got under way (one was paused) would wait for each other.
            busy = f"o.status IN ({marks(ACTIVE)})"
            values = list(ACTIVE)
            if stage == "metadata":
                busy = (f"({busy} OR (o.id<>i.id AND o.status IN ({marks(IN_PROGRESS)}) AND EXISTS "
                        "(SELECT 1 FROM batches ob WHERE ob.id=o.batch_id AND ob.status='running')))")
                values += IN_PROGRESS
            row = self.db.one(
                "SELECT i.id, i.run_id FROM items i JOIN batches b ON b.id=i.batch_id "
                "WHERE i.status=? AND b.status='running' AND (i.next_retry_at IS NULL OR i.next_retry_at<=?) "
                f"AND NOT EXISTS (SELECT 1 FROM items o WHERE o.video_id=i.video_id AND {busy}) "
                "ORDER BY i.priority DESC, i.batch_id, i.position LIMIT 1",
                (source, time.time(), *values))
            if not row or (stage == "download" and not self._make_room_for_audio()):
                return None
            self.db.execute(
                "UPDATE items SET status=?, run_id=run_id+1, progress=NULL, next_retry_at=NULL,"
                " attempts=attempts+?, updated_at=? WHERE id=?",
                (active, int(stage == "metadata"), time.time(), row["id"]))
            item = self.db.one("SELECT * FROM items WHERE id=?", (row["id"],))
            if stage == "metadata":  # a new run: later changes to the settings do not affect it
                item["run_config"] = json.dumps(self.configure(item))
                self.db.execute("UPDATE items SET run_config=? WHERE id=?", (item["run_config"], item["id"]))
        context = self._context.get(item["id"])
        if context and context["run"] == row["run_id"]:
            context["run"] = item["run_id"]  # the next stage of the same run takes over
        self.hub.mark(item["batch_id"], item["id"])
        return item

    def _make_room_for_audio(self) -> bool:
        """Keep the number of temporary audio files bounded; running batches come first."""
        held = self.db.all(
            "SELECT i.id, i.batch_id, i.status, b.status AS batch_status FROM items i JOIN batches b "
            "ON b.id=i.batch_id WHERE i.status IN ('transcribe_queued','transcribing') ORDER BY i.priority, i.id DESC")
        if len(held) < MAX_HELD_AUDIO:
            return True
        for row in held:
            if row["status"] == "transcribe_queued" and row["batch_status"] == "paused":
                self.db.execute("UPDATE items SET status='audio_queued', run_id=run_id+1, updated_at=? WHERE id=?",
                                (time.time(), row["id"]))
                self._release_audio(row["id"])
                self.hub.mark(row["batch_id"], row["id"])
                return True
        return False


    def _release_audio(self, item_id: int) -> None:
        """Delete an item's temporary audio but keep what the next download needs."""
        context = self._context.get(item_id)
        audio = context.pop("audio", None) if context else None
        if audio:
            shutil.rmtree(Path(audio).parent, ignore_errors=True)
            item = self.db.one("SELECT run_id FROM items WHERE id=?", (item_id,))
            context["run"] = item["run_id"]

    async def _gate(self, item: dict, cancel: threading.Event) -> float:
        """Wait for a request slot, and check just before the request that it may still be sent.
        Returns when it was sent, for the rate accounting."""
        def running() -> bool:
            batch = self.db.one("SELECT status FROM batches WHERE id=?", (item["batch_id"],))
            return bool(batch) and batch["status"] == "running"

        interval = max(self.settings.request_interval_seconds, self.min_interval)
        await self.gate.wait(interval, lambda: cancel.is_set() or not running())
        if cancel.is_set():
            raise Cancelled
        if not running():
            raise _Held
        return time.monotonic()

    async def _in_thread(self, pool, call, cancel: threading.Event):
        """Run blocking work. If this task is cancelled, tell the thread to stop and wait for it, so
        that nothing is deleted while it still has the file open."""
        future = asyncio.get_running_loop().run_in_executor(pool, call)
        future.add_done_callback(lambda done: done.cancelled() or done.exception())
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            cancel.set()
            await asyncio.wait({future}, timeout=STOP_WAIT_SECONDS)
            raise

    async def _worker(self, stage: str, index: int) -> None:
        while not self._stopping:
            try:
                item = self.claim(stage) if index < self._limit(stage) else None
                if item is None:
                    await asyncio.sleep(self.idle_seconds)
                    continue
                await self.process(stage, item)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("Worker %s failed", stage)
                await asyncio.sleep(1)

    async def process(self, stage: str, item: dict) -> None:
        owner = (item["id"], item["run_id"])
        cancel = self._cancels[owner] = threading.Event()
        started = time.monotonic()
        try:
            if not await self._complete_from_cache(item):
                await getattr(self, f"_stage_{stage}")(item, cancel)
        except (Cancelled, _StaleRun):
            pass  # the user action or the newer run already set the new status
        except _Held:  # back to where this stage takes work from; nothing was attempted
            self._update(item, status=STAGES[stage][0], progress=None,
                         attempts=item["attempts"] - (stage == "metadata"))
        except PipelineError as exc:
            self._fail(item, stage, exc.category, exc.detail)
        except asyncio.CancelledError:
            cancel.set()
            raise
        except Exception as exc:
            log.exception("Stage %s failed for %s", stage, item["video_id"])
            self._fail(item, stage, classify(exc), traceback.format_exc()[-4000:])
        finally:
            # Release ownership before any write that can fail, so sweep_orphans can recover the item.
            self._cancels.pop(owner, None)
            try:
                self._after_stage(item, time.monotonic() - started)
            except Exception:
                log.exception("Could not record the end of stage %s for %s", stage, item["video_id"])

    def _after_stage(self, item: dict, seconds: float) -> None:
        try:
            self.db.execute("UPDATE items SET processing_seconds=processing_seconds+? WHERE id=? AND run_id=?",
                            (seconds, item["id"], item["run_id"]))
        except Exception:
            log.exception("Could not record processing time for item %s", item["id"])
        current = self.db.one("SELECT status, run_id FROM items WHERE id=?", (item["id"],))
        if not current or current["run_id"] != item["run_id"] or current["status"] in TERMINAL + ("pending",):
            self._discard(item["id"], item["run_id"])
        self.hub.mark(item["batch_id"], item["id"])
        self._check_batch(item["batch_id"])

    def _update(self, item: dict, **fields) -> bool:
        """Apply a change only if nobody else has touched the item since it was claimed."""
        fields["updated_at"] = time.time()
        columns = ", ".join(f"{name}=?" for name in fields)
        changed = self.db.execute(f"UPDATE items SET {columns} WHERE id=? AND run_id=?",
                                  (*fields.values(), item["id"], item["run_id"])).rowcount
        self.hub.mark(item["batch_id"], item["id"])
        return bool(changed)

    def _publish(self, item: dict, **data) -> None:
        """Hand data to the next stage of this run. Call only right after a successful guarded update."""
        context = self._context.get(item["id"])
        if not context or context["run"] != item["run_id"]:
            context = self._context[item["id"]] = {"run": item["run_id"]}
        context.update(data)

    def _owned(self, item: dict) -> dict:
        context = self._context.get(item["id"])
        return context if context and context["run"] == item["run_id"] else {}

    def _discard(self, item_id: int, run_id: int | None = None) -> None:
        """Forget in-memory state and delete temporary audio, only if it belongs to ``run_id`` (or any run)."""
        context = self._context.get(item_id)
        if not context or (run_id is not None and context["run"] != run_id):
            return
        del self._context[item_id]
        if context.get("audio"):
            shutil.rmtree(Path(context["audio"]).parent, ignore_errors=True)

    def options(self, item: dict) -> dict:
        """The configuration of the item's current run."""
        frozen = item.get("run_config")
        config = json.loads(frozen) if frozen else self.configure(item)
        return {**config, "settings_key": settings_key(config)}

    def configure(self, item: dict) -> dict:
        """What the item would be processed with if a run started now."""
        batch = self.db.one("SELECT options FROM batches WHERE id=?", (item["batch_id"],))
        options = json.loads(batch["options"])
        chosen = json.loads(item.get("retry_options") or "{}")  # made for this video when retrying
        profile = chosen.get("profile") or options.get("profile") or self.settings.default_profile
        language = item.get("requested_language") or options.get("language") or "auto"
        model = self.settings.model_for(profile)
        return {"profile": profile, "language": language, "model": model,
                "beam": 1 if profile == "fast" else 5,
                "vad": chosen.get("vad", self.settings.vad_filter),
                "preprocessing": chosen.get("preprocessing", self.settings.audio_preprocessing),
                "device": self.settings.device}

    async def _complete_from_cache(self, item: dict) -> bool:
        if item["force_fresh"]:
            return False
        options = self.options(item)
        # Most videos need no model lookup. In particular, never import the inference
        # runtime under the claim transaction or on the event loop.
        identify = getattr(self.engine, "model_fingerprint", None) or getattr(self.engine, "model_revision", None)
        if identify and self.db.has_audio_candidate(item["video_id"], options["model"]):
            revision = await asyncio.to_thread(identify, options["model"])
            options["settings_key"] = settings_key({**options, "revision": revision}) if revision else None
            owner = self._cancels.get((item["id"], item["run_id"]))
            if owner is None or owner.is_set():
                raise Cancelled
        row = self.db.find_cached(item["video_id"], options["language"], bool(item["force_audio"]),
                                  options["model"], options["settings_key"])
        if not row:
            return False
        self._finish(item, row["id"], row["method"], row["language"], cached=True,
                     title=row["title"], duration=row["duration"])
        return True

    def _finish(self, item: dict, transcript_id: int, method: str, language: str | None,
                cached: bool = False, **extra) -> None:
        self._update(item, status="completed", transcript_id=transcript_id, rejected_id=None, method=method,
                     language=language,
                     progress=1.0, cached=int(cached), error_category=None, error_detail=None,
                     next_retry_at=None, auto_retries=0, interrupts=0, **extra)

    def _save(self, item: dict, *, segments, language, method, model, warnings, duration,
              quality: str, evidence: dict, source: str | None = None) -> int:
        current = self.db.one("SELECT title FROM items WHERE id=?", (item["id"],))
        options = self.options(item)
        # The revision that actually ran, should the files have changed since the run started.
        revision = evidence.get("model_fingerprint") or evidence.get("model_revision")
        key = settings_key({**options, "revision": revision})
        return self.db.save_transcript(
            video_id=item["video_id"], url=item["url"], title=current["title"] if current else item["title"],
            duration=duration, language=language, requested_language=options["language"], method=method,
            model=model, settings_key=key if method == "whisper" else "",
            text=to_text(segments, language), segments=segments, warnings=warnings, quality=quality,
            evidence=evidence, source=source)

    def _deliver(self, item: dict, *, method: str, language: str | None, **transcript) -> None:
        """Save the transcript and link it to the batch item in one transaction."""
        with self.db.transaction():
            current = self.db.one("SELECT run_id FROM items WHERE id=?", (item["id"],))
            if not current or current["run_id"] != item["run_id"]:
                raise _StaleRun
            transcript_id = self._save(item, method=method, language=language, **transcript)
            self._finish(item, transcript_id, method, language)

    def _keep_rejected(self, item: dict, *, method: str, language: str | None, **transcript) -> None:
        """Keep a rejected result for inspection only: never exported or reused."""
        with self.db.transaction():
            transcript_id = self._save(item, method=method, language=language, quality="rejected", **transcript)
            if not self._update(item, rejected_id=transcript_id):
                raise _StaleRun
            # Shown for inspection, unless an earlier good transcript is still linked.
            self.db.execute(
                "UPDATE items SET transcript_id=?, method=?, language=? WHERE id=? AND (transcript_id IS NULL"
                " OR transcript_id IN (SELECT id FROM transcripts WHERE usable=0))",
                (transcript_id, method, language, item["id"]))

    # Stages -------------------------------------------------------------------------------------
    async def _stage_metadata(self, item: dict, cancel: threading.Event) -> None:
        sent = await self._gate(item, cancel)
        info = await asyncio.to_thread(self.provider.fetch_metadata, item["video_id"])
        self.gate.succeeded(sent)
        if not self._update(item, title=info.title, duration=info.duration):
            return
        if info.live_status in ("is_live", "is_upcoming"):
            raise PipelineError("live_or_upcoming", f"Live status: {info.live_status}")
        self._publish(item, info=info)
        if item["force_audio"]:
            await self._queue_audio(item, "Audio transcription was requested.", "audio_not_authorized")
        else:
            self._update(item, status="caption_queued")

    async def _queue_audio(self, item: dict, note: str, unauthorized_category: str) -> None:
        if not item["audio_authorized"]:
            raise PipelineError(unauthorized_category, note)
        duration = self.db.one("SELECT duration FROM items WHERE id=?", (item["id"],))["duration"] or 0
        if duration > self.settings.max_audio_minutes * 60:
            raise PipelineError("too_long", f"The video is {duration / 60:.0f} min; the limit is "
                                f"{self.settings.max_audio_minutes} min (Settings).")
        model = self.options(item)["model"]
        if not await asyncio.to_thread(self.engine.is_downloaded, model):
            raise PipelineError("model_missing", f"Model '{model}' is not downloaded. {note}")
        self._update(item, status="audio_queued", note=note, progress=None)

    async def _stage_captions(self, item: dict, cancel: threading.Event) -> None:
        context = self._owned(item)
        if "info" not in context:
            self._update(item, status="pending")
            return
        info = context["info"]
        candidates: list[dict] = []  # readable, but not without doubts
        rejected: dict | None = None
        unreadable: list[str] = []
        failure: PipelineError | None = None
        fetches = 0
        for track in select_tracks(info, self.options(item)["language"]):
            for fmt, url in ((track.fmt, track.url), *track.alternates):
                if fetches >= MAX_CAPTION_FETCHES:
                    break
                sent = await self._gate(item, cancel)
                fetches += 1
                try:
                    raw = await asyncio.to_thread(self.provider.fetch_caption, replace(track, fmt=fmt, url=url))
                except PipelineError as exc:
                    if exc.category in STOP_CATEGORIES:  # never worked around with another track
                        raise
                    failure = failure or exc
                    continue
                self.gate.succeeded(sent)
                result, verdict = self._read_captions(info, track, fmt, raw)
                if result is None:
                    unreadable.append(f"The {fmt} captions could not be read.")
                    continue  # the same track in another format
                if verdict == "ok":
                    if cancel.is_set():
                        raise Cancelled
                    self._deliver(item, **result)
                    return
                if verdict == "warning":
                    candidates.append(result)
                else:
                    rejected = rejected or result
                break  # other formats of this track hold the same cues

        if cancel.is_set():
            raise Cancelled
        if candidates:  # prefer one known to be in the spoken language, then the priority order
            self._deliver(item, **min(candidates, key=lambda c: c["evidence"]["provenance"] != "original"))
            return
        if failure and CATEGORIES[failure.category].transient:
            raise failure  # retried later

        if rejected is None and not unreadable:
            if failure:
                if not item["audio_authorized"]:
                    raise failure
                await self._queue_audio(item, f"Captions could not be downloaded. {failure.detail[:300]}",
                                        failure.category)
                return
            category, note = "captions_unavailable", "No captions in the spoken language."
            if self.options(item)["language"] == "auto" and not original_language(info) and len(info.manual) > 1:
                category = "language_unknown"
                note = f"Captions exist in: {', '.join(sorted(info.manual))}."
            if not item["audio_authorized"]:
                raise PipelineError(category, note)
            await self._queue_audio(item, note, category)
            return

        note = "Captions rejected: " + " ".join(rejected["warnings"] if rejected else unreadable)
        if rejected:
            self._keep_rejected(item, **{k: v for k, v in rejected.items() if k != "quality"})
        if not (item["audio_authorized"] and self.settings.auto_audio_fallback):
            raise PipelineError("captions_incomplete", note)
        await self._queue_audio(item, note, "captions_incomplete")

    @staticmethod
    def _read_captions(info, track, fmt: str, raw: str) -> tuple[dict | None, str]:
        """Parse, clean and check one caption document. None when it holds nothing readable."""
        try:
            parsed, timing = check_timing(parse_captions(fmt, raw), info.duration)
            marked = [(s.start, s.end) for s in parsed if is_annotation(clean_line(s.text))]
            segments = clean_segments(parsed, track.language, drop_sound_tags=track.kind == "auto")
        except (ValueError, KeyError, TypeError, AttributeError):
            return None, ""
        if not segments:
            return None, ""
        report = assess(segments, info.duration, track.language, "captions", annotations=marked, timing=timing)
        if track.note:
            report.warn(track.note)
        return dict(segments=segments, language=track.language, method=f"{track.kind}_captions", model=None,
                    warnings=report.warnings, duration=info.duration, quality=report.quality, source=raw,
                    evidence={**report.metrics, "provenance": track.provenance}), report.verdict

    def _progress_callback(self, item: dict):
        """Thread-safe, throttled progress reporting."""
        loop = asyncio.get_running_loop()
        last = [-1.0]

        def report(value: float, language: str | None = None) -> None:
            if value - last[0] < 0.01:
                return
            last[0] = value
            fields = {"progress": round(value, 3)}
            if language:
                fields["language"] = language
            loop.call_soon_threadsafe(partial(self._update_if_active, item, **fields))

        return report

    def _update_if_active(self, item: dict, **fields) -> None:
        current = self.db.one("SELECT status, run_id FROM items WHERE id=?", (item["id"],))
        if current and current["run_id"] == item["run_id"] and current["status"] in ACTIVE:
            self._update(item, **fields)

    async def _stage_download(self, item: dict, cancel: threading.Event) -> None:
        if not item["audio_authorized"]:
            raise PipelineError("audio_not_authorized")
        self.temp_dir.mkdir(parents=True, exist_ok=True)
        free_mb = shutil.disk_usage(self.temp_dir).free // 2**20
        # The reserve, plus room for the audio itself (compressed audio is about 1 MB per minute).
        needed = self.settings.min_free_disk_mb + int((item["duration"] or 0) / 60 * AUDIO_MB_PER_MINUTE)
        if free_mb < needed:
            raise PipelineError("disk_full", f"{free_mb} MB free; {needed} MB required.")
        sent = await self._gate(item, cancel)
        directory = self.temp_dir / f"{item['id']}-{item['run_id']}"
        try:
            path = await self._in_thread(None, partial(
                self.provider.download_audio, item["video_id"], directory,
                self._progress_callback(item), cancel.is_set), cancel)
            self.gate.succeeded(sent)
            if not self._update(item, status="transcribe_queued", progress=None):
                raise Cancelled
            self._publish(item, audio=str(path))
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise

    async def _stage_whisper(self, item: dict, cancel: threading.Event) -> None:
        audio = self._owned(item).get("audio")
        if not audio or not Path(audio).is_file():
            self._update(item, status="pending")
            return
        options = self.options(item)
        language = options["language"]
        call = partial(
            self.engine.transcribe, audio, model=options["model"],
            language=None if language == "auto" else base_language(language),
            vad=options["vad"], preprocessing=options["preprocessing"],
            beam_size=options["beam"],
            max_seconds=self.settings.max_audio_minutes * 60,
            device_preference=options["device"], on_progress=self._progress_callback(item),
            should_cancel=cancel.is_set)
        try:
            result = await self._in_thread(self._whisper_pool, call, cancel)
        finally:
            # This run owns its audio directory, whatever has happened to the item since.
            shutil.rmtree(Path(audio).parent, ignore_errors=True)
        if cancel.is_set():
            raise Cancelled
        duration = result.get("duration") or item["duration"]
        timed, timing = check_timing(result["segments"], duration)
        segments = clean_segments(timed, result["language"])
        report = assess(segments, duration, result["language"], "whisper",
                        speech=result.get("speech"), timing=timing)
        notes = result.get("info", [])  # how it ran, as opposed to doubts about the text
        doubts = [w for w in result.get("warnings", []) if w not in notes]
        quality = "needs_review" if doubts and report.quality == "completed" else report.quality
        source = json.dumps([[s.start, s.end, s.text] for s in timed], ensure_ascii=False)
        transcript = dict(segments=segments, language=result["language"], method="whisper", model=options["model"],
                          warnings=doubts + report.warnings, duration=duration, source=source,
                          evidence={**report.metrics, **result.get("evidence", {}), "notes": notes})
        if quality == "rejected":
            if segments:
                self._keep_rejected(item, **transcript)
            category = "transcript_rejected" if report.metrics.get("rejected_for") == "coverage" else "empty_transcript"
            raise PipelineError(category, " ".join(transcript["warnings"]))
        self._deliver(item, quality=quality, **transcript)

    # Failures and completion --------------------------------------------------------------------
    def _fail(self, item: dict, stage: str, category: str, detail: str) -> None:
        current = self.db.one("SELECT run_id FROM items WHERE id=?", (item["id"],))
        if not current or current["run_id"] != item["run_id"]:
            return
        detail = redact(detail)
        self.db.execute(
            "INSERT INTO attempts(item_id, attempt, stage, category, detail, created_at) VALUES (?,?,?,?,?,?)",
            (item["id"], item["attempts"], stage, category, detail[:4000], time.time()))
        error = {"error_category": category, "error_detail": detail[:4000], "progress": None}

        if category == "bot_check":
            self.gate.rate_limited()
            self._pause_all(CATEGORIES[category].message)
            self._update(item, status="pending", **error)  # not the video's fault
            return
        if category == "rate_limited" and self.gate.rate_limited() >= RATE_LIMIT_PAUSE_AFTER:
            self._pause_all("YouTube keeps rate limiting requests. Wait a while, then resume.")
            self._update(item, status="pending", **error)
            return
        if CATEGORIES[category].transient and item["auto_retries"] < self.settings.max_retries:
            delay = min(self.settings.retry_base_seconds * 2 ** item["auto_retries"], 600)
            self._update(item, status="pending", auto_retries=item["auto_retries"] + 1,
                         next_retry_at=time.time() + delay, **error)
            return
        self._update(item, status="failed", **error)

    def _pause_all(self, reason: str) -> None:
        for batch in self.db.all("SELECT id FROM batches WHERE status='running'"):
            self.db.execute("UPDATE batches SET status='paused', pause_reason=? WHERE id=?", (reason, batch["id"]))
            self.hub.mark(batch["id"])

    def _check_batch(self, batch_id: int) -> None:
        unfinished = self.db.one(
            f"SELECT 1 x FROM items WHERE batch_id=? AND status NOT IN ({marks(TERMINAL)}) LIMIT 1",
            (batch_id, *TERMINAL))
        if not unfinished:
            changed = self.db.execute(
                "UPDATE batches SET status='completed', finished_at=?, pause_reason=NULL, "
                "options=json_remove(options, '$.export_result') "
                "WHERE id=? AND status IN ('running','paused')", (time.time(), batch_id)).rowcount
            if changed:
                self.export_ready.set()
                self.hub.mark(batch_id)

    # User actions -------------------------------------------------------------------------------
    def _batch(self, batch_id: int) -> dict:
        batch = self.db.one("SELECT * FROM batches WHERE id=?", (batch_id,))
        if not batch:
            raise ActionError("Batch not found")
        return batch

    def _item(self, item_id: int) -> dict:
        item = self.db.one("SELECT * FROM items WHERE id=?", (item_id,))
        if not item:
            raise ActionError("Video not found")
        return item

    def pause(self, batch_id: int) -> None:
        """No new stage or outbound request starts. A request already sent, and a transcription already
        running, finish; their items then wait."""
        if self._batch(batch_id)["status"] == "running":
            self.db.execute("UPDATE batches SET status='paused' WHERE id=?", (batch_id,))
            self.hub.mark(batch_id)

    def resume(self, batch_id: int) -> None:
        if self._batch(batch_id)["status"] != "paused":
            raise ActionError("Only a paused batch can be resumed")
        self.db.execute("UPDATE batches SET status='running', pause_reason=NULL WHERE id=?", (batch_id,))
        self.hub.mark(batch_id)
        self._check_batch(batch_id)

    def cancel_batch(self, batch_id: int) -> None:
        self._batch(batch_id)
        rows = self.db.all(f"SELECT id, status FROM items WHERE batch_id=? AND status NOT IN ({marks(TERMINAL)})",
                           (batch_id, *TERMINAL))
        with self.db.transaction():
            self.db.execute(
                f"UPDATE items SET status='cancelled', progress=NULL, run_id=run_id+1, updated_at=? "
                f"WHERE batch_id=? AND status NOT IN ({marks(TERMINAL)})", (time.time(), batch_id, *TERMINAL))
            self.db.execute("UPDATE batches SET status='cancelled', finished_at=?, pause_reason=NULL WHERE id=?",
                            (time.time(), batch_id))
        for row in rows:
            self._stop_item(row["id"])
            self.hub.mark(batch_id, row["id"])
        self.hub.mark(batch_id)

    def delete_batch(self, batch_id: int) -> None:
        self.cancel_batch(batch_id)
        self.db.execute("DELETE FROM batches WHERE id=?", (batch_id,))  # transcripts stay in the library
        self.db.purge_hidden()  # except those already removed from it

    def _stop_item(self, item_id: int) -> None:
        for (owner_id, _), event in self._cancels.items():
            if owner_id == item_id:
                event.set()  # the running worker cleans up when it notices
        context = self._context.get(item_id)
        if context and (item_id, context["run"]) not in self._cancels:
            self._discard(item_id)

    def _end_item(self, item_id: int, status: str) -> None:
        item = self._item(item_id)
        if item["status"] in ("completed", "skipped", "cancelled") or (status == "cancelled" and
                                                                       item["status"] == "failed"):
            raise ActionError(f"This video is already {item['status']}")
        self.db.execute("UPDATE items SET status=?, progress=NULL, next_retry_at=NULL, run_id=run_id+1,"
                        " updated_at=? WHERE id=?", (status, time.time(), item_id))
        self._stop_item(item_id)
        self.hub.mark(item["batch_id"], item_id)
        self._check_batch(item["batch_id"])

    def skip(self, item_id: int) -> None:
        self._end_item(item_id, "skipped")

    def cancel_item(self, item_id: int) -> None:
        self._end_item(item_id, "cancelled")

    def prioritize(self, item_id: int) -> None:
        item = self._item(item_id)
        if item["status"] in TERMINAL:
            raise ActionError("Only queued videos can be prioritised")
        top = self.db.one("SELECT COALESCE(MAX(priority), 0) p FROM items")["p"]
        self.db.execute("UPDATE items SET priority=?, next_retry_at=NULL WHERE id=?", (top + 1, item_id))
        self.hub.mark(item["batch_id"], item_id)

    def use_version(self, item_id: int, transcript_id: int) -> None:
        """Make an earlier or later transcript the one this batch video shows and exports. Only ever
        the user's choice: no score decides which version is better."""
        item = self._item(item_id)
        if item["status"] not in TERMINAL:
            raise ActionError("This video is queued or being processed")
        row = self.db.one("SELECT method, language FROM transcripts WHERE id=? AND video_id=? AND usable=1 "
                          "AND hidden=0", (transcript_id, item["video_id"]))
        if not row:
            raise ActionError("That transcript is not a usable version of this video")
        self.db.execute(
            "UPDATE items SET transcript_id=?, method=?, language=?, status='completed', rejected_id=NULL,"
            " error_category=NULL, error_detail=NULL, progress=1.0, run_id=run_id+1, updated_at=? WHERE id=?",
            (transcript_id, row["method"], row["language"], time.time(), item_id))
        self.hub.mark(item["batch_id"], item_id)
        self._check_batch(item["batch_id"])

    def retry(self, item_id: int, *, use_audio: bool = False, authorize_audio: bool = False,
              force_fresh: bool = False, language: str | None = None, vad: bool | None = None,
              preprocessing: str | None = None, profile: str | None = None) -> None:
        item = self._item(item_id)
        if item["status"] not in TERMINAL:
            raise ActionError("This video is already queued or being processed")
        authorized = bool(item["audio_authorized"]) or authorize_audio
        if use_audio and not authorized:
            raise ActionError("Confirm that you are authorised to access the audio first")
        # Re-running a video that has a result means the user wants a new one, not the cached one.
        # The old transcript stays linked until a new one has been committed.
        chosen = {k: v for k, v in (("vad", vad), ("preprocessing", preprocessing), ("profile", profile))
                  if v is not None}
        has_result = bool(self.db.one("SELECT 1 x FROM transcripts WHERE id=? AND usable=1", (item["transcript_id"],)))
        fresh = force_fresh or (has_result and (not use_audio or item["method"] == "whisper"))
        with self.db.transaction():
            self.db.execute(
                "UPDATE items SET status='pending', run_id=run_id+1, auto_retries=0, interrupts=0,"
                " next_retry_at=NULL, error_category=NULL, error_detail=NULL, note=NULL, cached=0,"
                " rejected_id=NULL, progress=NULL, processing_seconds=0, run_config=NULL,"
                " force_audio=?, audio_authorized=?, force_fresh=?, requested_language=?, retry_options=?, updated_at=?"
                " WHERE id=?",
                (int(use_audio or (item["force_audio"] and authorized)), int(authorized), int(fresh),
                 language or item["requested_language"],
                 json.dumps(chosen) if chosen else None, time.time(), item_id))
            self.db.execute("UPDATE batches SET status='running', finished_at=NULL "
                            "WHERE id=? AND status IN ('completed','cancelled')", (item["batch_id"],))
        self.hub.mark(item["batch_id"], item_id)

    def retry_failed(self, batch_id: int, *, use_audio: bool = False, authorize_audio: bool = False) -> int:
        self._batch(batch_id)
        if use_audio and not authorize_audio:
            raise ActionError("Confirm that you are authorised to access the audio first")
        where, params = "batch_id=? AND status='failed'", [batch_id]
        if use_audio:
            where += f" AND error_category IN ({marks(AUDIO_RETRY_CATEGORIES)})"
            params += AUDIO_RETRY_CATEGORIES
        # What retry() does for one video with its defaults, as one statement: thousands of separate
        # ones would hold up the server.
        with self.db.transaction():
            count = self.db.execute(
                "UPDATE items SET status='pending', run_id=run_id+1, auto_retries=0, interrupts=0,"
                " next_retry_at=NULL, error_category=NULL, error_detail=NULL, note=NULL, cached=0,"
                " rejected_id=NULL, progress=NULL, processing_seconds=0, run_config=NULL, retry_options=NULL,"
                " force_audio=(? OR (force_audio AND (audio_authorized OR ?))),"
                " audio_authorized=(audio_authorized OR ?),"
                " force_fresh=(EXISTS (SELECT 1 FROM transcripts t WHERE t.id=items.transcript_id AND t.usable=1)"
                "   AND (? = 0 OR method='whisper')),"
                f" updated_at=? WHERE {where}",
                (int(use_audio), int(authorize_audio), int(authorize_audio), int(use_audio), time.time(),
                 *params)).rowcount
            self.db.execute("UPDATE batches SET status='running', finished_at=NULL "
                            "WHERE id=? AND status IN ('completed','cancelled') AND ?", (batch_id, count > 0))
        self.hub.mark(batch_id)
        return count

    # Statistics ---------------------------------------------------------------------------------
    def batch_stats(self, batch_id: int, view=None) -> dict:
        view = view or self.db  # an export passes its snapshot
        batch = view.one("SELECT * FROM batches WHERE id=?", (batch_id,))
        if not batch:
            raise ActionError("Batch not found")
        now = time.time()
        done = "cached=0 AND processing_seconds>0"
        groups = view.all(
            "SELECT status, method IS 'whisper' whisper, force_audio, COUNT(*) n, SUM(cached) cached,"
            f" SUM({done}) measured, SUM(CASE WHEN {done} THEN processing_seconds END) seconds,"
            f" SUM(CASE WHEN {done} AND duration>0 THEN processing_seconds END) timed_seconds,"
            f" SUM(CASE WHEN {done} THEN duration END) timed_media,"
            " SUM(duration) media, SUM(duration>0) known,"
            " SUM(status='pending' AND next_retry_at>?) retrying, MIN(CASE WHEN next_retry_at>? THEN next_retry_at END)"
            " next_retry FROM items WHERE batch_id=? GROUP BY status, whisper, force_audio", (now, now, batch_id))
        counts: dict[str, int] = {}
        for g in groups:
            counts[g["status"]] = counts.get(g["status"], 0) + g["n"]
        eta = (estimate_remaining(groups, self.settings.caption_workers)
               if batch["status"] == "running" else None)
        stats = compute_stats(counts, cached=sum(g["cached"] or 0 for g in groups),
                              active_seconds=batch["active_seconds"], eta=eta)
        waiting = [g["next_retry"] for g in groups if g["next_retry"]]
        stats.update(
            retrying=sum(g["retrying"] or 0 for g in groups),
            next_retry_seconds=max(0, round(min(waiting) - now)) if waiting else None,
            paused_seconds=round(batch["paused_seconds"]), queued_seconds=round(batch["queued_seconds"]),
            retry_seconds=round(batch["retry_seconds"]),
            cooldown_wait_seconds=round(batch["cooldown_wait_seconds"]))
        engine = getattr(self.engine, "status", None)
        if engine:
            stats["gpu_failed"] = engine().get("gpu_disabled") or {}
        review = view.one(
            "SELECT SUM(i.status='completed' AND t.quality='needs_review') needs_review,"
            " SUM(i.status='failed' AND i.rejected_id IS NOT NULL) rejected"
            " FROM items i LEFT JOIN transcripts t INDEXED BY idx_transcripts_review ON t.id=i.transcript_id"
            " WHERE i.batch_id=?", (batch_id,))
        stats.update(needs_review=review["needs_review"] or 0, rejected=review["rejected"] or 0)
        stats["cooldown_seconds"] = self.gate.remaining()
        return stats
