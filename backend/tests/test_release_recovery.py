"""R2: exercise live ticks, not a manual sweep or a restart."""
import asyncio
import sqlite3

import pytest


async def test_ticker_survives_concurrent_faults_and_requeues_orphan(harness, monkeypatch):
    p = harness.pipeline
    batch = harness.batch()
    orphan = p.claim("metadata")
    original = harness.db.execute
    faults = set()
    restored = False

    def execute(sql, params=()):
        if not restored:
            for marker in ("next_retry_at=?", "active_seconds=active_seconds+"):
                if marker in sql:
                    faults.add(marker)
                    raise sqlite3.OperationalError("disk is full")
        return original(sql, params)

    monkeypatch.setattr(harness.db, "execute", execute)
    ticker = asyncio.create_task(p._ticker())
    try:
        async with asyncio.timeout(6):
            while len(faults) < 2:
                await asyncio.sleep(0.05)
            assert harness.item(batch)["status"] == "metadata"
            restored = True
            while harness.item(batch)["status"] != "pending":
                await asyncio.sleep(0.05)
            assert not ticker.done()
            assert not p._update(orphan, status="failed")
            await harness.drain()
            assert harness.status(batch) == "completed" and harness.item(batch)["transcript_id"]
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)


@pytest.mark.parametrize("block_finish", [False, True])
async def test_time_failure_cannot_strand_committed_transcript(harness, monkeypatch, block_finish):
    batch = harness.batch()
    original = harness.db.execute
    faults = []
    restored = False

    def execute(sql, params=()):
        if "processing_seconds=processing_seconds+" in sql or (
                block_finish and not restored and "UPDATE batches SET status='completed'" in sql):
            faults.append(sql)
            raise sqlite3.OperationalError("read-only")
        return original(sql, params)

    monkeypatch.setattr(harness.db, "execute", execute)
    await harness.drain()
    saved = harness.item(batch)
    assert saved["status"] == "completed" and saved["transcript_id"] and faults
    assert harness.status(batch) == ("running" if block_finish else "completed")
    ticker = asyncio.create_task(harness.pipeline._ticker())
    try:
        async with asyncio.timeout(6):
            if block_finish:
                attempts = len(faults)
                while len(faults) == attempts:
                    await asyncio.sleep(0.05)
            restored = True
            while harness.status(batch) != "completed":
                await asyncio.sleep(0.05)
            assert harness.db.one("SELECT finished_at FROM batches")["finished_at"]
            assert harness.item(batch) == saved
            assert harness.db.one("SELECT COUNT(*) n FROM transcripts")["n"] == 1
    finally:
        ticker.cancel()
        await asyncio.gather(ticker, return_exceptions=True)
