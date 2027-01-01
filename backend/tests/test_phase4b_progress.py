"""U2: what a batch's time was spent on, and what is said about the GPU."""
from fakes import video_id
from transcriball.errors import PipelineError


def spent(harness, batch):
    row = harness.db.one("SELECT active_seconds a, paused_seconds p, queued_seconds q, retry_seconds r,"
                         " cooldown_wait_seconds c FROM batches WHERE id=?", (batch,))
    return tuple(row[k] for k in "apqrc")


async def test_u2_working_paused_queued_retry_and_cooldown_time_are_kept_apart(harness):
    first = harness.batch(videos=[video_id(0)])
    second = harness.batch(videos=[video_id(1)])
    harness.provider.errors[video_id(0)] = [PipelineError("network", "time-out")]
    item = harness.pipeline.claim("metadata")
    harness.pipeline.count_active_time(1)  # the first works, the second waits its turn
    assert spent(harness, first) == (1, 0, 0, 0, 0) and spent(harness, second) == (0, 0, 1, 0, 0)

    harness.pipeline.settings.retry_base_seconds = 600
    await harness.pipeline.process("metadata", item)
    harness.pipeline.pause(second)
    harness.pipeline.count_active_time(2)
    assert spent(harness, first) == (1, 0, 0, 2, 0) and spent(harness, second) == (0, 2, 1, 0, 0)
    stats = harness.pipeline.batch_stats(first)
    assert stats["retrying"] == 1 and 590 <= stats["next_retry_seconds"] <= 600 and stats["eta_seconds"] is None

    harness.pipeline.resume(second)
    harness.pipeline.gate.cooldown_base = 60
    harness.pipeline.gate.rate_limited()
    harness.pipeline.count_active_time(4)
    assert spent(harness, second) == (0, 2, 1, 0, 4) and spent(harness, first) == (1, 0, 0, 2, 4)


async def test_u2_a_failed_gpu_is_reported_with_the_batch(harness):
    batch = harness.batch()
    assert "gpu_failed" not in harness.pipeline.batch_stats(batch)  # an engine that cannot say
    harness.engine.status = lambda: {"gpu_disabled": {"small": "CUDA out of memory"}}
    assert harness.pipeline.batch_stats(batch)["gpu_failed"] == {"small": "CUDA out of memory"}
