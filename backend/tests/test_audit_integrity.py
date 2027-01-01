"""Regression tests for the Phase 3 audit findings F1, F2, F3 and F6."""
import asyncio
import io
import json
import sqlite3
import threading
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from fakes import FakeEngine, FakeProvider, video_id
from transcriball import api as api_module
from transcriball import db as db_module
from transcriball.errors import PipelineError
from transcriball.main import create_app


async def wait_for(condition, timeout=10):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


async def to_audio_queue(harness):
    """Run the metadata and captions stages of the only video."""
    for stage in ("metadata", "captions"):
        await harness.pipeline.process(stage, harness.pipeline.claim(stage))


def temp_files(harness):
    return [p for p in (harness.tmp_path / "temp").rglob("*") if p.is_file()]


# F1: a stale run must not touch a newer run ---------------------------------------------------------
async def test_f1_stale_download_finishing_late_leaves_the_new_run_alone(harness):
    harness.provider.add(video_id(0), manual=False)
    batch = harness.batch(audio_authorized=True)
    release, entered = threading.Event(), threading.Event()
    original = harness.provider.download_audio
    calls = []

    def download(vid, directory, on_progress, should_cancel):
        calls.append(directory)
        if len(calls) == 1:  # ignores cancellation, like a stalled connection
            entered.set()
            release.wait(10)
            path = original(vid, directory, lambda *_: None, should_cancel)
            on_progress(0.42)  # a late progress report from the old run
            return path
        return original(vid, directory, on_progress, should_cancel)

    harness.provider.download_audio = download
    await to_audio_queue(harness)
    old = asyncio.create_task(harness.pipeline.process("download", harness.pipeline.claim("download")))
    await wait_for(entered.is_set)
    item_id = harness.item(batch)["id"]
    harness.pipeline.cancel_item(item_id)
    harness.pipeline.retry(item_id)
    await to_audio_queue(harness)
    await harness.pipeline.process("download", harness.pipeline.claim("download"))  # the new run's audio
    await asyncio.sleep(0.4)
    release.set()
    await old

    after_old = harness.item(batch)
    assert after_old["status"] == "transcribe_queued" and after_old["progress"] is None
    await harness.pipeline.process("whisper", harness.pipeline.claim("whisper"))
    assert harness.item(batch)["status"] == "completed"
    assert len(calls) == 2, "the audio was downloaded again"
    assert not temp_files(harness)
    assert not [p for p in (harness.tmp_path / "temp").glob("*") if p.is_dir()]
    assert after_old["processing_seconds"] < 0.4, "the old run's time was charged to the new run"


# F2: storage failures -------------------------------------------------------------------------------
def failing_writes(db, monkeypatch, *needles):
    """Make matching statements fail until the returned function is called."""
    original = db.execute
    broken = [True]

    def execute(sql, params=()):
        if broken[0] and any(n in sql for n in needles):
            raise sqlite3.OperationalError("database or disk is full")
        return original(sql, params)

    monkeypatch.setattr(db, "execute", execute)
    return lambda: broken.__setitem__(0, False)


async def test_f2_a_job_recovers_after_error_and_time_bookkeeping_both_fail(harness, monkeypatch):
    harness.provider.errors[video_id(0)] = [ValueError("boom")]
    batch = harness.batch()
    repair = failing_writes(harness.db, monkeypatch, "INSERT INTO attempts", "processing_seconds=processing_seconds+")
    item = harness.pipeline.claim("metadata")
    with pytest.raises(sqlite3.OperationalError):
        await harness.pipeline.process("metadata", item)
    repair()
    assert harness.pipeline.sweep_orphans() == 1, "the dead worker still owns the item"
    await harness.drain()
    assert harness.item(batch)["status"] == "completed"


def test_f2_a_failed_commit_is_rolled_back_and_the_connection_stays_usable(harness):
    batch = harness.batch()
    with pytest.raises(sqlite3.IntegrityError):
        with harness.db.transaction() as conn:
            conn.execute("PRAGMA defer_foreign_keys=ON")  # the violation surfaces at COMMIT
            conn.execute("INSERT INTO items(batch_id, position, video_id, url, updated_at) VALUES (999,0,'x','u',0)")
    assert not harness.db.conn.in_transaction
    assert harness.db.one("SELECT COUNT(*) n FROM items")["n"] == 1
    with harness.db.transaction() as conn:
        conn.execute("UPDATE batches SET name='after' WHERE id=?", (batch,))
    assert harness.db.one("SELECT name FROM batches")["name"] == "after"


async def test_f2_transcript_and_batch_link_are_saved_together_or_not_at_all(harness, monkeypatch):
    batch = harness.batch()
    original = harness.db.execute

    def execute(sql, params=()):
        if sql.startswith("UPDATE items SET") and "transcript_id=?" in sql:
            raise sqlite3.OperationalError("database or disk is full")
        return original(sql, params)

    monkeypatch.setattr(harness.db, "execute", execute)
    await harness.drain()
    assert harness.item(batch)["status"] == "failed"
    assert harness.db.one("SELECT COUNT(*) n FROM transcripts")["n"] == 0, "orphaned transcript left behind"


# F3: the last good transcript survives retries and library deletion ---------------------------------
def make_client(tmp_path, **options):
    app = create_app(database=tmp_path / "api.db", provider=FakeProvider(), engine=FakeEngine(),
                     dist=tmp_path, idle_seconds=0.005, **options)
    return TestClient(app, base_url="http://127.0.0.1:8765")


def finished(client, batch_id):
    for _ in range(500):
        batch = client.get(f"/api/batches/{batch_id}").json()
        if batch["status"] == "completed":
            return batch
        time.sleep(0.02)
    raise AssertionError("batch did not finish")


def run_batch(client, count=1):
    client.put("/api/settings", json={"request_interval_seconds": 0, "retry_base_seconds": 0})
    text = "\n".join(f"https://youtu.be/{video_id(i)}" for i in range(count))
    return finished(client, client.post("/api/batches", json={"text": text}).json()["id"])


def only_item(client, batch_id):
    return client.get(f"/api/batches/{batch_id}/items").json()["items"][0]


def export(client, batch_id):
    archive = zipfile.ZipFile(io.BytesIO(client.get(f"/api/batches/{batch_id}/export").content))
    transcripts = [n for n in archive.namelist() if n.startswith("Title ")]
    return transcripts, json.loads(archive.read("batch_report.json"))


def test_f3_a_failed_retry_keeps_the_previous_transcript(tmp_path):
    with make_client(tmp_path) as client:
        batch = run_batch(client)
        before = only_item(client, batch["id"])
        provider = client.app.state.pipeline.provider
        provider.errors[video_id(0)] = [PipelineError("unavailable")]
        assert client.post(f"/api/items/{before['id']}/retry").status_code == 200
        finished(client, batch["id"])
        after = only_item(client, batch["id"])
        assert (after["status"], after["transcript_id"]) == ("failed", before["transcript_id"])
        assert after["usable"] and after["method"] == before["method"]
        names, report = export(client, batch["id"])
        assert len(names) == 1, "the earlier transcript is no longer exportable from its batch"
        assert report["videos"][0]["transcript_from_earlier_attempt"] is True


def test_f3_removing_from_the_library_does_not_empty_finished_batches(tmp_path):
    with make_client(tmp_path) as client:
        batch = run_batch(client)
        transcript = only_item(client, batch["id"])["transcript_id"]
        assert client.delete(f"/api/transcripts/{transcript}").json()["hidden"] is True
        assert client.get("/api/transcripts").json()["total"] == 0
        item = only_item(client, batch["id"])
        assert (item["status"], item["transcript_id"]) == ("completed", transcript)
        assert len(export(client, batch["id"])[0]) == 1
        client.app.state.pipeline.provider.metadata_calls.clear()
        again = run_batch(client)  # a removed transcript is not reused
        assert only_item(client, again["id"])["cached"] == 0
        # Once no batch needs it, it is really gone.
        client.delete(f"/api/batches/{batch['id']}")
        assert client.get(f"/api/transcripts/{transcript}").status_code == 404


def test_f3_permanent_deletion_says_what_is_missing(tmp_path):
    with make_client(tmp_path) as client:
        batch = run_batch(client)
        transcript = only_item(client, batch["id"])["transcript_id"]
        assert client.delete(f"/api/transcripts/{transcript}?permanent=true").status_code == 200
        item = only_item(client, batch["id"])
        assert (item["status"], item["error"]["category"]) == ("failed", "transcript_deleted")
        stats = client.get(f"/api/batches/{batch['id']}").json()["stats"]
        assert (stats["completed"], stats["failed"]) == (0, 1)
        assert export(client, batch["id"])[0] == []


# F6: one snapshot per archive, no abandoned files --------------------------------------------------
def test_f6_an_export_taken_while_a_video_finishes_is_consistent(tmp_path, monkeypatch):
    with make_client(tmp_path, run_pipeline=False) as client:
        db = client.app.state.pipeline.db
        batch = db.create_batch("B", {}, [{"video_id": video_id(i), "url": f"u{i}"} for i in range(2)], [])

        def complete(n):
            ident = db.save_transcript(video_id=video_id(n), url="u", title=f"Title {n}", duration=1,
                                       language="en", requested_language="auto", method="manual_captions",
                                       model=None, settings_key="", text="hello", segments=[], warnings=[])
            db.execute("UPDATE items SET status='completed', transcript_id=?, title=? WHERE batch_id=? AND video_id=?",
                       (ident, f"Title {n}", batch, video_id(n)))

        complete(0)
        # Finish the second video right after the export has read the list of videos.
        pending = [lambda: complete(1)]
        reader = getattr(db_module, "Snapshot", db_module.Database)
        original = reader.all

        def read(self, sql, params=()):
            rows = original(self, sql, params)
            if " FROM items WHERE batch_id=? ORDER BY position" in sql and pending:
                pending.pop()()
            return rows

        monkeypatch.setattr(reader, "all", read)
        names, report = export(client, batch)
        assert not pending, "the interleaving did not happen"
        done = [v for v in report["videos"] if v["status"] == "completed"]
        assert len(names) == len(done) == report["stats"]["completed"] == 1


def test_f6_failed_and_abandoned_archives_are_removed(tmp_path, monkeypatch):
    folder = tmp_path / "data" / "exports"
    folder.mkdir(parents=True)
    (folder / "left-by-a-crash.zip").write_bytes(b"x")
    with make_client(tmp_path) as client:
        assert not list(folder.glob("*.zip")), "an archive abandoned by an earlier run was kept"
        batch = run_batch(client)

        def full(destination, *_, **__):
            destination.write_bytes(b"half an archive")
            raise OSError(28, "No space left on device")

        monkeypatch.setattr(api_module, "build_zip", full)
        with pytest.raises(OSError):
            client.get(f"/api/batches/{batch['id']}/export")
        assert not list(folder.glob("*.zip"))
