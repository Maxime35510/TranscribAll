import asyncio
import threading

from fakes import video_id
from transcriball.errors import PipelineError


async def wait_for(condition, timeout=10):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.01)


# Lifecycle ----------------------------------------------------------------------------------------
async def test_captions_lifecycle_completes_batch(harness):
    batch = harness.batch(3)
    await harness.drain()
    assert [i["status"] for i in harness.items(batch)] == ["completed"] * 3
    assert harness.item(batch)["method"] == "manual_captions"
    assert harness.status(batch) == "completed"
    assert not harness.engine.calls and not harness.provider.downloads


async def test_automatic_captions_are_used_when_there_are_no_manual_ones(harness):
    harness.provider.add(video_id(0), manual=False, auto=True)
    batch = harness.batch()
    await harness.drain()
    assert harness.item(batch)["method"] == "auto_captions"


async def test_audio_is_not_fetched_without_authorisation(harness):
    harness.provider.add(video_id(0), manual=False)
    batch = harness.batch()
    await harness.drain()
    item = harness.item(batch)
    assert (item["status"], item["error_category"]) == ("failed", "captions_unavailable")
    assert not harness.provider.downloads


async def test_authorised_audio_is_transcribed_then_deleted(harness):
    harness.provider.add(video_id(0), manual=False)
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    item = harness.item(batch)
    assert (item["status"], item["method"]) == ("completed", "whisper")
    assert harness.engine.calls[0]["model"] == "small" and harness.engine.calls[0]["language"] is None
    assert harness.provider.downloads and not harness.provider.downloads[0].exists()


async def test_a_looping_transcription_is_not_a_success(harness):
    harness.engine.text = "thank you for watching this video"
    batch = harness.batch(audio_authorized=True, force_audio=True)
    await harness.drain()
    assert harness.item(batch)["error_category"] == "empty_transcript"


async def test_unknown_language_can_be_chosen_on_retry(harness):
    info = harness.provider.add(video_id(0))
    info.language, info.manual["de"] = None, info.manual["en"]
    batch = harness.batch()
    await harness.drain()
    assert harness.item(batch)["error_category"] == "language_unknown"
    harness.pipeline.retry(harness.item(batch)["id"], language="de")
    await harness.drain()
    assert (harness.item(batch)["status"], harness.item(batch)["language"]) == ("completed", "de")


async def test_force_audio_skips_captions(harness):
    batch = harness.batch(audio_authorized=True, force_audio=True)
    await harness.drain()
    assert harness.item(batch)["method"] == "whisper"


async def test_incomplete_captions_are_not_a_success(harness):
    harness.provider.add(video_id(0), duration=600, until=0.2)
    batch = harness.batch()
    await harness.drain()
    item = harness.item(batch)
    assert (item["status"], item["error_category"]) == ("failed", "captions_incomplete")
    assert harness.db.transcript(item["transcript_id"])["usable"] == 0  # preview only


async def test_incomplete_captions_fall_back_to_audio_when_authorised(harness):
    harness.provider.add(video_id(0), duration=600, until=0.2)
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    assert (harness.item(batch)["status"], harness.item(batch)["method"]) == ("completed", "whisper")


async def test_missing_model_is_reported_before_downloading_audio(harness):
    harness.provider.add(video_id(0), manual=False)
    harness.engine.downloaded = False
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    assert harness.item(batch)["error_category"] == "model_missing"
    assert not harness.provider.downloads


async def test_live_stream_in_progress(harness):
    harness.provider.add(video_id(0), live="is_live")
    batch = harness.batch()
    await harness.drain()
    assert harness.item(batch)["error_category"] == "live_or_upcoming"


# Retries ------------------------------------------------------------------------------------------
async def test_transient_errors_are_retried(harness):
    harness.provider.errors[video_id(0)] = [PipelineError("network", "timed out")] * 2
    batch = harness.batch()
    await harness.drain()
    item = harness.item(batch)
    assert (item["status"], item["attempts"]) == ("completed", 3)
    assert harness.db.one("SELECT COUNT(*) n FROM attempts")["n"] == 2


async def test_retries_are_bounded(harness):
    harness.provider.errors[video_id(0)] = [PipelineError("network")] * 99
    batch = harness.batch()
    await harness.drain()
    assert (harness.item(batch)["status"], harness.item(batch)["attempts"]) == ("failed", 4)


async def test_permanent_errors_are_not_retried(harness):
    harness.provider.errors[video_id(0)] = [PipelineError("unavailable")] * 5
    batch = harness.batch()
    await harness.drain()
    assert (harness.item(batch)["status"], harness.item(batch)["attempts"]) == ("failed", 1)


async def test_backoff_delays_the_next_attempt(harness):
    harness.pipeline.settings.retry_base_seconds = 60
    harness.provider.errors[video_id(0)] = [PipelineError("network")]
    batch = harness.batch()
    await harness.drain()
    item = harness.item(batch)
    assert item["status"] == "pending" and item["next_retry_at"] > item["updated_at"] + 50
    assert harness.pipeline.claim("metadata") is None


async def test_unexpected_exceptions_are_classified(harness):
    harness.provider.errors[video_id(0)] = [ValueError("Private video. Sign in")]
    batch = harness.batch()
    await harness.drain()
    assert harness.item(batch)["error_category"] == "restricted"


async def test_bot_check_pauses_all_batches_without_failing_videos(harness):
    harness.provider.errors[video_id(0)] = [PipelineError("bot_check")]
    first, second = harness.batch(2), harness.batch(videos=[video_id(9)])
    await harness.drain()
    assert harness.status(first) == harness.status(second) == "paused"
    assert harness.item(first)["status"] == "pending"
    assert len(harness.provider.metadata_calls) == 1
    harness.pipeline.resume(first)
    await harness.drain()
    assert harness.status(first) == "completed" and harness.status(second) == "paused"


async def test_repeated_rate_limits_pause(harness):
    harness.pipeline.settings.max_retries = 10
    harness.provider.errors[video_id(0)] = [PipelineError("rate_limited")] * 10
    batch = harness.batch()
    await harness.drain()
    assert harness.status(batch) == "paused"
    assert len(harness.provider.metadata_calls) == 4


async def test_retry_failed(harness):
    harness.provider.errors[video_id(0)] = [PipelineError("unavailable")]
    batch = harness.batch(2)
    await harness.drain()
    assert harness.pipeline.retry_failed(batch) == 1
    assert harness.status(batch) == "running"
    await harness.drain()
    assert harness.status(batch) == "completed"
    assert harness.item(batch)["status"] == "completed"


# Pause, resume, skip, cancel ------------------------------------------------------------------------
async def test_pause_and_resume(harness):
    batch = harness.batch(3)
    fetch = harness.provider.fetch_metadata

    def pause_mid_request(video):
        harness.pipeline.pause(batch)
        return fetch(video)

    harness.provider.fetch_metadata = pause_mid_request
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    harness.provider.fetch_metadata = fetch
    # A request already sent finishes. One not yet sent is not: see test_phase4b_queue.
    assert harness.item(batch)["status"] == "caption_queued"
    await harness.drain()
    assert [i["status"] for i in harness.items(batch)] == ["caption_queued", "pending", "pending"]
    harness.pipeline.resume(batch)
    await harness.drain()
    assert harness.status(batch) == "completed"


async def test_skip_cancel_and_prioritise(harness):
    batch = harness.batch(4)
    first, second, third, fourth = harness.items(batch)
    harness.pipeline.skip(first["id"])
    harness.pipeline.cancel_item(second["id"])
    harness.pipeline.prioritize(fourth["id"])
    assert harness.pipeline.claim("metadata")["id"] == fourth["id"]
    assert [i["status"] for i in harness.items(batch)][:3] == ["skipped", "cancelled", "pending"]


async def test_stale_worker_cannot_overwrite_a_skip(harness):
    batch = harness.batch()
    item = harness.pipeline.claim("metadata")
    harness.pipeline.skip(item["id"])
    await harness.pipeline.process("metadata", item)
    assert harness.item(batch)["status"] == "skipped"


async def test_cancelling_a_running_transcription(harness):
    harness.provider.add(video_id(0), manual=False)
    harness.engine.block = threading.Event()
    batch = harness.batch(audio_authorized=True)
    await harness.pipeline.start()
    try:
        await wait_for(harness.engine.started.is_set)
        harness.pipeline.cancel_batch(batch)
        await wait_for(lambda: not harness.provider.downloads[0].exists())
        assert harness.item(batch)["status"] == "cancelled"
        assert harness.status(batch) == "cancelled"
    finally:
        await harness.pipeline.stop()


# Cache --------------------------------------------------------------------------------------------
async def test_cache_reuse_needs_no_network(harness):
    harness.batch()
    await harness.drain()
    harness.provider.metadata_calls.clear()
    second = harness.batch()
    await harness.drain()
    item = harness.item(second)
    assert (item["status"], item["cached"]) == ("completed", 1)
    assert item["title"] == f"Title {video_id(0)}"
    assert not harness.provider.metadata_calls
    assert harness.pipeline.batch_stats(second)["cached"] == 1


async def test_force_fresh_language_and_force_audio_bypass_the_cache(harness):
    harness.batch()
    await harness.drain()
    for options in ({"force_fresh": True}, {"language": "fr"}, {"audio_authorized": True, "force_audio": True}):
        harness.provider.metadata_calls.clear()
        batch = harness.batch(**options)
        await harness.drain()
        assert harness.item(batch)["cached"] == 0 and harness.provider.metadata_calls, options


async def test_whisper_cache_depends_on_the_model(harness):
    harness.batch(audio_authorized=True, force_audio=True)
    await harness.drain()
    same = harness.batch(audio_authorized=True, force_audio=True)
    other = harness.batch(audio_authorized=True, force_audio=True, profile="high")
    await harness.drain()
    assert harness.item(same)["cached"] == 1
    assert harness.item(other)["cached"] == 0


async def test_retrying_a_successful_video_transcribes_again(harness):
    batch = harness.batch()
    await harness.drain()
    harness.pipeline.retry(harness.item(batch)["id"])
    await harness.drain()
    assert harness.item(batch)["cached"] == 0
    assert len(harness.provider.metadata_calls) == 2


# Recovery -----------------------------------------------------------------------------------------
async def test_recovery_after_a_crash(harness):
    harness.provider.add(video_id(1), manual=False)
    batch = harness.batch(3, audio_authorized=True)
    harness.db.execute("UPDATE items SET status='completed' WHERE batch_id=? AND position=0", (batch,))
    harness.db.execute("UPDATE items SET status='transcribing', progress=0.4 WHERE batch_id=? AND position=1", (batch,))
    harness.db.execute("UPDATE items SET status='caption_queued' WHERE batch_id=? AND position=2", (batch,))
    leftover = harness.tmp_path / "temp" / "old"
    leftover.mkdir(parents=True)
    harness.db.close()  # the process dies

    harness.open()
    harness.pipeline.recover()
    assert [i["status"] for i in harness.items(batch)] == ["completed", "pending", "pending"]
    assert not leftover.exists()
    await harness.drain()
    assert harness.status(batch) == "completed"


async def test_a_video_that_keeps_crashing_is_eventually_failed(harness):
    batch = harness.batch()
    for _ in range(5):
        harness.db.execute("UPDATE items SET status='transcribing'")
        harness.pipeline.recover()
    assert (harness.item(batch)["status"], harness.item(batch)["error_category"]) == ("failed", "interrupted")
    assert harness.status(batch) == "completed"


async def test_clean_shutdown_and_restart_finishes_the_batch(harness):
    harness.provider.add(video_id(0), manual=False)
    harness.engine.block = threading.Event()
    batch = harness.batch(audio_authorized=True)
    await harness.pipeline.start()
    await wait_for(harness.engine.started.is_set)
    await harness.pipeline.stop()
    assert harness.item(batch)["status"] == "pending" and harness.item(batch)["interrupts"] == 0
    harness.db.close()

    harness.engine.block = None
    harness.open()
    await harness.pipeline.start()
    try:
        await wait_for(lambda: harness.status(batch) == "completed")
        assert harness.item(batch)["status"] == "completed"
    finally:
        await harness.pipeline.stop()


# Scale and progress -------------------------------------------------------------------------------
async def test_large_batch_with_background_workers(harness):
    batch = harness.batch(1500)
    for n in range(0, 1500, 100):
        harness.provider.errors[video_id(n)] = [PipelineError("unavailable")]
    await harness.pipeline.start()
    try:
        await wait_for(lambda: harness.status(batch) == "completed", timeout=120)
    finally:
        await harness.pipeline.stop()
    stats = harness.pipeline.batch_stats(batch)
    assert (stats["total"], stats["completed"], stats["failed"], stats["percent"]) == (1500, 1485, 15, 100.0)
    assert len(harness.provider.metadata_calls) == 1500
