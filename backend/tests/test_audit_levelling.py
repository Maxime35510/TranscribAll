"""Regression tests for audit finding P1 (levelling must not blow up noise or clip)."""
import numpy as np

from transcriball.loudness import level_volume

RATE = 16000
rng = np.random.default_rng(1)


def noise(seconds, level):
    return (rng.standard_normal(int(seconds * RATE)) * level).astype(np.float32)


def speech_like(seconds, level):
    """Bursts of tone with short silences, like syllables."""
    t = np.arange(int(seconds * RATE))
    burst = ((t // 2400) % 3 != 2).astype(np.float32)
    return (level * np.sqrt(2) * np.sin(t * 0.2) * burst).astype(np.float32)


def rms(samples):
    return float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))


def test_p1_a_quiet_noise_floor_alone_is_not_amplified():
    samples = noise(30, 3e-4)
    before = rms(samples)
    level_volume(samples)
    assert rms(samples) < before * 2  # it was raised a hundredfold


def test_p1_a_long_pause_keeps_its_room_noise_low():
    pause = noise(30, 3e-4)
    samples = np.concatenate([speech_like(5, 0.05) + noise(5, 3e-4), pause.copy(),
                              speech_like(5, 0.05) + noise(5, 3e-4)])
    level_volume(samples)
    middle = samples[15 * RATE:25 * RATE]
    assert rms(middle) < 0.005, rms(middle)  # it reached 0.03
    assert rms(samples[RATE:4 * RATE]) > 0.05


def test_p1_quiet_speech_above_the_noise_is_still_brought_up():
    samples = np.concatenate([speech_like(5, 0.1), noise(3, 2e-4), speech_like(8, 0.002) + noise(8, 2e-4)])
    level_volume(samples)
    assert rms(samples[10 * RATE:15 * RATE]) > 0.04


def test_p1_an_impulse_is_not_clipped_flat():
    samples = speech_like(6, 0.01)
    samples[3 * RATE:3 * RATE + 4] = [0.9, -0.9, 0.9, -0.9]
    level_volume(samples)
    assert np.abs(samples).max() < 0.9999
    assert rms(samples[RATE:2 * RATE]) > 0.05  # one click does not hold the speech back


def test_p1_loud_peaks_keep_headroom():
    samples = speech_like(4, 0.02)
    samples[::4000] = 0.5  # a very peaky recording
    level_volume(samples)
    assert np.abs(samples).max() <= 1.0 and np.mean(np.abs(samples) > 0.98) < 1e-3


async def test_q4_audio_treatment_can_be_chosen_per_retry_and_keeps_the_previous_result(harness):
    harness.provider.add("vid00000000", manual=False)
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    first = harness.item(batch)
    assert (harness.engine.calls[-1]["preprocessing"], harness.engine.calls[-1]["vad"]) == ("level", True)
    harness.pipeline.retry(first["id"], use_audio=True, preprocessing="none", vad=False)
    assert harness.item(batch)["transcript_id"] == first["transcript_id"]
    await harness.drain()
    second = harness.item(batch)
    assert (harness.engine.calls[-1]["preprocessing"], harness.engine.calls[-1]["vad"]) == ("none", False)
    assert second["transcript_id"] != first["transcript_id"] and len(harness.engine.calls) == 2
    rows = harness.db.all("SELECT settings_key FROM transcripts ORDER BY id")
    assert [r["settings_key"] for r in rows] == [
        "beam=5;vad=1;audio=level2;rev=-", "beam=5;vad=0;audio=none;rev=-"]  # beam and revision since 4B


async def test_q4_a_doubt_raised_by_recognition_means_needs_review_and_a_note_does_not(harness):
    """A language mismatch is a reason to listen; how the job ran (device, memory) is not."""
    doubt = "The audio sounds like 'fr' (99%) but 'en' was selected."
    note = "Ran on the CPU: not enough free GPU memory."
    recognise = harness.engine.transcribe

    def with_remarks(*warnings, info):
        def transcribe(*args, **kwargs):
            return {**recognise(*args, **kwargs), "warnings": [*warnings, *info], "info": info}
        return transcribe

    for vid in ("vid00000000", "vid00000001"):
        harness.provider.add(vid, manual=False)
    qualities = []
    for vid, engine in (("vid00000000", with_remarks(doubt, info=[])), ("vid00000001", with_remarks(info=[note]))):
        harness.engine.transcribe = engine
        batch = harness.batch(videos=[vid], audio_authorized=True)
        await harness.drain()
        row = harness.db.one("SELECT quality, warnings FROM transcripts WHERE id=?",
                             (harness.item(batch)["transcript_id"],))
        qualities.append((row["quality"], doubt in row["warnings"], note in row["warnings"]))
    assert qualities == [("needs_review", True, False), ("completed", False, False)], qualities
