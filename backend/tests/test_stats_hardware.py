from transcriball.errors import classify
from transcriball.hardware import choose_device
from transcriball.stats import compute_stats, estimate_remaining


def test_failures_count_as_processed_but_not_successful():
    stats = compute_stats({"completed": 3, "failed": 2, "skipped": 1, "pending": 2, "transcribing": 1,
                           "audio_queued": 1})
    assert (stats["total"], stats["processed"], stats["completed"], stats["failed"]) == (10, 6, 3, 2)
    assert (stats["processing"], stats["pending"], stats["percent"]) == (1, 3, 60.0)


def group(status, n, *, whisper=0, force_audio=0, seconds=None, media=None, known=None):
    done = status in ("completed", "failed")
    return {"status": status, "whisper": whisper, "force_audio": force_audio, "n": n,
            "measured": n if done else 0, "seconds": seconds if done else None,
            "timed_seconds": seconds if done and media else None, "timed_media": media if done else None,
            "media": media, "known": n if known is None and media else known or 0}


def test_eta_only_with_enough_measurements():
    # Changed in Phase 4B (audit U2): the estimate is by kind of work, not batch time per finished video.
    pending = group("pending", 6)
    assert estimate_remaining([group("completed", 2, seconds=20), pending]) is None
    assert estimate_remaining([group("completed", 4, seconds=40), pending]) == 60
    assert estimate_remaining([group("completed", 4, seconds=40), pending], caption_workers=2) == 30
    assert estimate_remaining([group("completed", 4, seconds=40)]) is None  # nothing left
    assert compute_stats({})["percent"] == 0.0


def test_audio_is_estimated_from_its_length_and_not_from_captions():
    quick = group("completed", 3, seconds=3)
    audio = group("pending", 2, force_audio=1, media=7200, known=2)
    assert estimate_remaining([quick, audio]) is None  # no recognition has been measured
    measured = group("completed", 1, whisper=1, force_audio=1, seconds=300, media=1200)
    assert estimate_remaining([quick, measured, audio]) == 1800  # 7200 s at 0.25
    short = group("completed", 1, whisper=1, force_audio=1, seconds=30, media=60)
    assert estimate_remaining([short, audio]) is None  # one short clip says too little
    unknown_length = group("pending", 2, force_audio=1)
    assert estimate_remaining([measured, unknown_length]) == 600  # taken to be as long as what was measured


def test_undecided_videos_follow_the_share_seen_so_far():
    groups = [group("completed", 3, seconds=30), group("completed", 1, whisper=1, seconds=100, media=1000),
              group("caption_queued", 4, media=4000, known=4)]
    # three in four use captions at 10 s each, one in four is recognised at 0.1 s per second
    assert estimate_remaining(groups) == round(3 * 10 + 0.25 * 4000 * 0.1)


def test_progress_never_reads_100_before_the_end():
    assert compute_stats({"completed": 19999, "pending": 1})["percent"] == 99.9
    assert compute_stats({"completed": 20000})["percent"] == 100.0


HW = {"cuda_usable": True, "gpus": [{"vram_free_mb": 1700}], "cuda_compute_types": ["int8", "int8_float32", "float32"],
      "cpu_compute_types": ["int8", "float32"]}


def test_small_gpu_takes_only_models_that_fit():
    assert choose_device("small", "auto", HW) == ("cuda", "int8_float32")
    assert choose_device("large-v3", "auto", HW) == ("cpu", "int8")
    assert choose_device("small", "cpu", HW) == ("cpu", "int8")
    assert choose_device("small", "auto", {**HW, "cuda_usable": False}) == ("cpu", "int8")
    assert choose_device("medium", "auto", HW) == ("cuda", "int8_float32")


def test_forcing_the_gpu_ignores_neither_free_memory_nor_the_size_of_the_card():
    # Changed after audit finding P2: a forced GPU used to be allowed to exceed the free memory.
    busy = {**HW, "gpus": [{"vram_total_mb": 2048, "vram_free_mb": 100}]}
    assert choose_device("medium", "auto", busy) == ("cpu", "int8")
    assert choose_device("medium", "cuda", busy) == ("cpu", "int8")
    assert choose_device("large-v3", "cuda", busy) == ("cpu", "int8")


def test_error_classification():
    assert classify("ERROR: [youtube] x: Sign in to confirm you're not a bot") == "bot_check"
    assert classify("HTTP Error 429: Too Many Requests") == "rate_limited"
    assert classify("Video unavailable. This video has been removed") == "unavailable"
    assert classify("Sign in to confirm your age") == "restricted"
    assert classify("Library cublas64_12.dll is not found") == "dependency"
    assert classify("CUDA out of memory") == "gpu_memory"
    assert classify("Read timed out") == "network"
    assert classify("[Errno 28] No space left on device") == "disk_full"
    assert classify("something odd") == "unknown"
