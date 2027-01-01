"""B1/F7: slow clients, bounded exports, retry-all and exported versions."""
import asyncio
import io
import json
import sqlite3
import threading
import zipfile

import pytest

from fakes import video_id
from test_phase4b_review import start, transcribed
from transcriball import api
from transcriball.db import Database
from transcriball.errors import PipelineError


class Socket:
    def __init__(self, stuck=False):
        self.stuck, self.received, self.closed = stuck, [], False

    async def send_text(self, text):
        if self.stuck:
            await asyncio.sleep(3600)
        self.received.append(json.loads(text))

    async def close(self):
        self.closed = True


async def test_b1_a_stuck_client_delays_nobody_and_is_told_to_refetch():
    clients: set = set()
    stuck, quick = api.Client(Socket(stuck=True), clients), api.Client(Socket(), clients)
    clients |= {stuck, quick}
    for n in range(100):
        for client in list(clients):
            client.push(json.dumps({"messages": [{"n": n}]}))
        await asyncio.sleep(0.02)  # broadcasts are spaced out; a healthy client keeps up
    await asyncio.sleep(0.05)
    assert [m["messages"][0].get("n") for m in quick.socket.received] == list(range(100))
    assert stuck.queue.qsize() <= api.CLIENT_BACKLOG
    waiting = [json.loads(stuck.queue.get_nowait())["messages"][0] for _ in range(stuck.queue.qsize())]
    assert waiting[0] == {"type": "refresh"}  # what it missed is replaced by one instruction
    for client in (stuck, quick):
        client.sender.cancel()


async def test_b1_retry_all_matches_retrying_one_by_one(harness):
    for n in range(4):
        harness.provider.add(video_id(n), manual=False)
    harness.provider.errors[video_id(3)] = [PipelineError("unavailable", "gone")]
    batch = harness.batch(4)
    await harness.drain()
    items = harness.items(batch)
    assert [i["status"] for i in items] == ["failed"] * 4
    assert harness.pipeline.retry_failed(batch, use_audio=True, authorize_audio=True) == 3
    after = harness.items(batch)
    assert [(i["status"], i["force_audio"], i["audio_authorized"]) for i in after] == [
        ("pending", 1, 1)] * 3 + [("failed", 0, 0)]
    assert [i["run_id"] for i in after][:3] == [i["run_id"] + 1 for i in items][:3]
    assert harness.status(batch) == "running"
    await harness.drain()
    assert [i["status"] for i in harness.items(batch)] == ["completed"] * 3 + ["failed"]
    assert harness.pipeline.retry_failed(batch) == 1  # and without audio


def test_f7_an_export_reads_one_transcript_at_a_time(tmp_path, monkeypatch):
    client, engine = start(tmp_path)
    with client:
        item = transcribed(client)
        client.put("/api/settings", json={"request_interval_seconds": 0, "include_headers": False})
        client.post(f"/api/items/{item['id']}/retry-audio", json={"profile": "fast"})
        from test_api import finished
        finished(client, item["batch_id"])
        versions = client.get(f"/api/transcripts/{item['transcript_id']}/versions").json()["versions"]

        queries = []
        from transcriball.db import Snapshot
        original = Snapshot.all, Snapshot.one
        monkeypatch.setattr(Snapshot, "all", lambda self, sql, params=(): queries.append(sql) or original[0](
            self, sql, params))
        monkeypatch.setattr(Snapshot, "one", lambda self, sql, params=(): queries.append(sql) or original[1](
            self, sql, params))
        response = client.post("/api/transcripts/export", json={"ids": [v["id"] for v in versions]})
        assert client.get(f"/api/batches/{item['batch_id']}/export").status_code == 200
        assert not any("t.*" in q or "SELECT * FROM transcripts" in q for q in queries)
        assert all(q.rstrip().endswith("WHERE id=?") for q in queries if " text FROM transcripts" in q
                   or " text, " in q)
        archive = zipfile.ZipFile(io.BytesIO(response.content))
        names = archive.namelist()
        assert len([n for n in names if n.endswith(".txt") and n not in ("review_warnings.txt",
                                                                        "several_versions.txt")]) == 2
        assert "2 selected versions" in archive.read("several_versions.txt").decode()
        first = archive.read(names[0]).decode()
        assert not first.startswith("Title:")  # the app's setting applies when the request says nothing


def test_b1_reads_do_not_wait_for_a_writer_and_reuse_one_connection(tmp_path):
    db = Database(tmp_path / "read.db")
    count = "SELECT COUNT(*) n FROM settings"
    with db.snapshot() as view:
        first = view.conn
    with db.transaction() as conn:  # a writer in the middle of its work
        conn.execute("INSERT INTO settings VALUES ('x', '1')")
        with db.snapshot() as view:
            assert view.conn is first and view.one(count)["n"] == 0
    with db.snapshot() as view:
        assert view.conn is first and view.one(count)["n"] == 1  # reused, and not stale
    db.close()
    with pytest.raises(sqlite3.ProgrammingError):
        first.execute("SELECT 1")


async def test_f7_waiting_exports_hold_no_worker_thread(harness):
    release, started = threading.Event(), []

    def build(view):
        started.append(1)
        release.wait(10)
        return "done"

    # More than the default pool ever has threads.
    exports = [asyncio.create_task(api._export(harness.pipeline, build)) for _ in range(40)]
    await asyncio.sleep(0.2)
    assert len(started) == 1
    assert await asyncio.wait_for(asyncio.to_thread(lambda: "free"), 2) == "free"
    release.set()
    assert await asyncio.gather(*exports) == ["done"] * 40
