"""F4: pause, duplicate work, shutdown and temporary files."""
import asyncio
import threading
import time

from fakes import video_id
from transcriball.errors import Cancelled
from transcriball.pipeline import MAX_HELD_AUDIO

VID = video_id(0)


def spy(harness, name):
    calls = []
    original = getattr(harness.provider, name)

    def wrapper(*args):
        calls.append(args)
        return original(*args)

    setattr(harness.provider, name, wrapper)
    return calls


async def pause_while_waiting(harness, batch, stage):
    item = harness.pipeline.claim(stage)
    harness.pipeline.gate.cooldown_until = time.monotonic() + 60  # the worker waits at the gate
    task = asyncio.create_task(harness.pipeline.process(stage, item))
    await asyncio.sleep(0.05)
    harness.pipeline.pause(batch)
    await asyncio.wait_for(task, 2)
    harness.pipeline.gate.cooldown_until = 0
    return harness.item(batch)


async def test_f4_pause_during_the_rate_gate_wait_sends_no_request(harness):
    harness.provider.add(VID)
    batch = harness.batch()
    item = await pause_while_waiting(harness, batch, "metadata")
    assert harness.provider.metadata_calls == []
    assert (item["status"], item["attempts"]) == ("pending", 0)

    harness.pipeline.resume(batch)
    fetches = spy(harness, "fetch_caption")
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    item = await pause_while_waiting(harness, batch, "captions")
    assert fetches == [] and item["status"] == "caption_queued"

    harness.pipeline.resume(batch)
    await harness.drain()
    assert harness.item(batch)["status"] == "completed" and harness.item(batch)["attempts"] == 1


async def test_f4_pause_during_the_rate_gate_wait_starts_no_download(harness):
    harness.provider.add(VID, manual=False)
    batch = harness.batch(audio_authorized=True)
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    await harness.pipeline.process("captions", harness.pipeline.claim("captions"))
    item = await pause_while_waiting(harness, batch, "download")
    assert harness.provider.downloads == [] and item["status"] == "audio_queued"


async def test_f4_the_same_video_in_two_batches_is_processed_once(harness):
    harness.provider.add(VID)
    first, second = harness.batch(), harness.batch()
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    assert harness.item(first)["status"] == "caption_queued"
    assert harness.pipeline.claim("metadata") is None  # the copy waits, also between stages
    await harness.drain()
    assert [harness.item(b)["status"] for b in (first, second)] == ["completed", "completed"]
    assert len(harness.provider.metadata_calls) == 1 and harness.item(second)["cached"]


async def test_f4_a_paused_copy_does_not_block_another_batch_and_cannot_deadlock(harness):
    harness.provider.add(VID)
    first = harness.batch()
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    harness.pipeline.pause(first)
    second = harness.batch()
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    harness.pipeline.resume(first)  # now both are between stages
    await harness.drain()
    assert [harness.item(b)["status"] for b in (first, second)] == ["completed", "completed"]


class HeldDownload:
    """A download that keeps its file open until it is told to stop, as yt-dlp does on Windows."""

    def __init__(self, harness):
        self.started, self.release = threading.Event(), threading.Event()
        harness.provider.download_audio = self.download

    def download(self, vid, directory, on_progress, should_cancel):
        directory.mkdir(parents=True, exist_ok=True)
        with open(directory / "audio.webm.part", "wb") as handle:
            handle.write(b"partial")
            self.started.set()
            while not should_cancel():
                if self.release.wait(0.01):
                    break
            time.sleep(0.1)  # still open a moment after being told to stop
        if should_cancel():
            raise Cancelled
        path = directory / "audio.webm"
        path.write_bytes(b"audio")
        return path


async def queued_for_download(harness, **options):
    harness.provider.add(VID, manual=False)
    batch = harness.batch(audio_authorized=True, **options)
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    await harness.pipeline.process("captions", harness.pipeline.claim("captions"))
    return batch


async def started(event):
    assert await asyncio.to_thread(event.wait, 5)


async def test_f4_shutdown_waits_for_the_open_file_before_deleting(harness):
    fake = HeldDownload(harness)
    batch = await queued_for_download(harness)
    task = asyncio.create_task(harness.pipeline.process("download", harness.pipeline.claim("download")))
    harness.pipeline._tasks.append(task)
    await started(fake.started)
    await harness.pipeline.stop()
    assert list(harness.pipeline.temp_dir.iterdir()) == []
    assert harness.item(batch)["status"] == "pending"


async def test_f4_cancel_then_retry_keeps_the_new_runs_files(harness):
    fake = HeldDownload(harness)
    batch = await queued_for_download(harness)
    item_id = harness.item(batch)["id"]
    old = asyncio.create_task(harness.pipeline.process("download", harness.pipeline.claim("download")))
    await started(fake.started)
    harness.pipeline.cancel_item(item_id)
    harness.pipeline.retry(item_id)
    harness.provider.download_audio = type(harness.provider).download_audio.__get__(harness.provider)
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    await harness.pipeline.process("captions", harness.pipeline.claim("captions"))
    await harness.pipeline.process("download", harness.pipeline.claim("download"))
    await old
    held = [p.parent.name for p in harness.pipeline.temp_dir.glob("*/audio.webm")]
    assert len(held) == 1 and len(list(harness.pipeline.temp_dir.iterdir())) == 1
    await harness.drain()
    assert harness.item(batch)["status"] == "completed" and list(harness.pipeline.temp_dir.iterdir()) == []


async def test_f4_an_interrupted_download_leaves_no_file(harness):
    def broken(vid, directory, on_progress, should_cancel):
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "audio.webm.part").write_bytes(b"half")
        raise ConnectionError("connection reset")

    harness.provider.download_audio = broken
    batch = await queued_for_download(harness)
    await harness.pipeline.process("download", harness.pipeline.claim("download"))
    assert harness.item(batch)["error_category"] == "network"
    assert list(harness.pipeline.temp_dir.iterdir()) == []


async def test_f4_abandoned_run_directories_are_collected_and_owned_ones_kept(harness):
    batch = await queued_for_download(harness)
    await harness.pipeline.process("download", harness.pipeline.claim("download"))
    temp = harness.pipeline.temp_dir
    (temp / "999-3").mkdir()
    (temp / "999-3" / "audio.webm").write_bytes(b"left over")
    (temp / "notes").mkdir()  # not ours
    assert harness.pipeline.sweep_temp() == 1
    item = harness.item(batch)
    assert sorted(p.name for p in temp.iterdir()) == sorted(["notes", *[
        p.name for p in temp.glob(f"{item['id']}-*")]])
    assert len(list(temp.glob(f"{item['id']}-*/audio.webm"))) == 1


async def test_f4_temporary_audio_is_bounded_even_across_paused_batches(harness):
    count = MAX_HELD_AUDIO + 4
    for n in range(count):
        harness.provider.add(video_id(n), manual=False)
    batches = []
    for start in range(0, count, 2):
        batch = harness.batch(videos=[video_id(start), video_id(start + 1)], audio_authorized=True)
        batches.append(batch)
        for stage in ("metadata", "metadata", "captions", "captions", "download", "download"):
            item = harness.pipeline.claim(stage)
            await harness.pipeline.process(stage, item)
        harness.pipeline.pause(batch)
        assert len(list(harness.pipeline.temp_dir.glob("*/audio.webm"))) <= MAX_HELD_AUDIO
    released = sum(i["status"] == "audio_queued" for b in batches for i in harness.items(b))
    assert released == count - MAX_HELD_AUDIO  # downloaded again when resumed
    for batch in batches:
        harness.pipeline.resume(batch)
    await harness.drain()
    assert all(i["status"] == "completed" for b in batches for i in harness.items(b))
