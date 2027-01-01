"""Regression tests for audit findings Q1 (omissions and timing) and Q5 (quality travels with exports)."""
import io
import json
import math
import time
import zipfile

import pytest
from fastapi.testclient import TestClient

from fakes import FakeEngine, FakeProvider, json3, video_id
from transcriball.captions import Segment, clean_segments, parse_json3
from transcriball.export import format_txt
from transcriball.main import create_app
from transcriball.quality import assess, check_timing


def captions(duration=300, drop=range(0)):
    """The audit fixture: one cue every 4 seconds; ``drop`` removes cues by index."""
    events = json.loads(json3(duration))["events"]
    return json.dumps({"events": [e for i, e in enumerate(events) if i not in drop]})


def segments(raw):
    return clean_segments(parse_json3(raw), "en")


def whisper_result(found, duration=300.0, speech=None):
    def transcribe(audio, *, model, language, on_progress, should_cancel, **options):
        result = {"segments": found, "language": "en", "duration": duration, "warnings": []}
        if speech is not None:
            result["speech"] = speech
        return result
    return transcribe


ONE_SENTENCE = [Segment(10.0, 11.3, "This is the only sentence that was recognised.")]


# Q1: the two fixtures from the audit ----------------------------------------------------------------
def test_q1_captions_with_96_seconds_missing_need_review():
    found = segments(captions(300, drop=range(25, 49)))
    report = assess(found, 300, "en", "captions")
    assert report.quality == "needs_review"
    assert report.metrics["gaps"] == [[100.0, 196.0]]
    assert report.metrics["coverage_evidence"] == "caption timing only"
    assert any("1:40" in w and "3:16" in w for w in report.warnings), report.warnings


def test_q1_one_sentence_in_five_minutes_is_rejected():
    assert assess(ONE_SENTENCE, 300, "en", "whisper").quality == "rejected"


async def test_q1_rejected_audio_transcript_is_kept_but_not_a_success(harness):
    harness.provider.add(video_id(0), manual=False, duration=300)
    harness.engine.transcribe = whisper_result(ONE_SENTENCE)
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    item = harness.item(batch)
    assert (item["status"], item["error_category"]) == ("failed", "transcript_rejected")
    kept = harness.db.transcript(item["transcript_id"])
    assert (kept["quality"], kept["usable"]) == ("rejected", 0)
    assert kept["text"] == ONE_SENTENCE[0].text


# Q1: timing -----------------------------------------------------------------------------------------
def test_q1_invalid_timestamps_are_repaired_and_reported():
    raw = [Segment(0, 4, "first line of the talk"), Segment(math.nan, 8, "second line of the talk"),
           Segment(-3, 12, "third line of the talk"), Segment(16, 12, "fourth line of the talk"),
           Segment(16, math.inf, "fifth line of the talk")]
    fixed, problems = check_timing(raw, 20)
    assert problems["invalid"] == 4
    assert all(math.isfinite(s.start) and math.isfinite(s.end) and 0 <= s.start <= s.end for s in fixed)
    assert [s.text for s in fixed] == [s.text for s in raw]
    assert assess(raw, 20, "en", "captions").quality == "rejected"  # most of the timing is broken
    one_bad = [Segment(i * 4, i * 4 + 4, f"line number {i} of the talk") for i in range(10)]
    one_bad[3] = Segment(12, 11, "a reversed line of the talk")
    assert assess(one_bad, 40, "en", "captions").quality == "needs_review"


def test_q1_text_timed_after_the_end_of_the_recording_needs_review():
    found = segments(captions(60)) + [Segment(200, 204, "this cannot belong to a one minute video")]
    report = assess(found, 60, "en", "captions")
    assert report.quality == "needs_review" and any("after the end" in w for w in report.warnings)


def test_q1_one_stretched_cue_does_not_count_as_coverage():
    found = segments(captions(40)) + [Segment(40, 300, "thanks")]
    report = assess(found, 300, "en", "captions")
    assert report.quality != "completed", report.warnings


@pytest.mark.parametrize("duration,drop", [
    (60, range(3, 15)),  # intro only
    (60, range(0, 12)),  # outro only
    (40, range(3, 7)),  # missing turns in the middle of a short clip
])
def test_q1_missing_parts_of_short_videos_need_review(duration, drop):
    assert assess(segments(captions(duration, drop)), duration, "en", "captions").quality == "needs_review"


# Q1: silence versus missed speech ------------------------------------------------------------------
def test_q1_a_gap_without_speech_is_not_reported_for_audio():
    found = segments(captions(300, drop=range(25, 49)))
    speech = [[0.0, 100.0], [196.0, 300.0]]
    report = assess(found, 300, "en", "whisper", speech=speech)
    assert report.quality == "completed", report.warnings
    assert report.metrics["coverage_evidence"] == "speech detector on the audio"


def test_q1_detected_speech_without_text_is_reported():
    found = segments(captions(300, drop=range(25, 49)))
    report = assess(found, 300, "en", "whisper", speech=[[0.0, 300.0]])
    assert report.quality == "needs_review"
    assert report.metrics["uncovered_speech"][0][0] == pytest.approx(101, abs=1.5)
    rejected = assess(ONE_SENTENCE, 300, "en", "whisper", speech=[[5.0, 280.0]])
    assert rejected.quality == "rejected"


# Q5: review status and warnings in every export ------------------------------------------------------
GOOD, GAPPY = video_id(0), video_id(1)


@pytest.fixture
def client(tmp_path):
    provider = FakeProvider()
    provider.add(GOOD, title="Complete talk", duration=300)
    info = provider.add(GAPPY, title="Gappy talk", duration=300)
    provider.captions[info.manual["en"][0]["url"]] = captions(300, drop=range(25, 49))
    app = create_app(database=tmp_path / "api.db", provider=provider, engine=FakeEngine(), dist=tmp_path,
                     idle_seconds=0.005)
    with TestClient(app, base_url="http://127.0.0.1:8765") as client:
        client.put("/api/settings", json={"request_interval_seconds": 0, "retry_base_seconds": 0})
        batch = client.post("/api/batches", json={"text": f"https://youtu.be/{GOOD}\nhttps://youtu.be/{GAPPY}"}).json()
        for _ in range(500):
            batch = client.get(f"/api/batches/{batch['id']}").json()
            if batch["status"] == "completed":
                break
            time.sleep(0.02)
        client.batch = batch
        yield client


def items(client):
    return client.get(f"/api/batches/{client.batch['id']}/items").json()["items"]


def unzip(response):
    archive = zipfile.ZipFile(io.BytesIO(response.content))
    return {name: archive.read(name).decode("utf-8") for name in archive.namelist()}


def test_q5_the_api_separates_completed_from_needs_review(client):
    assert [i["outcome"] for i in items(client)] == ["completed", "needs_review"]
    assert [i["status"] for i in items(client)] == ["completed", "completed"]
    assert (client.batch["stats"]["needs_review"], client.batch["stats"]["rejected"]) == (1, 0)


@pytest.mark.parametrize("headers", [True, False])
@pytest.mark.parametrize("timestamps", [True, False])
def test_q5_every_export_carries_the_review_status(client, headers, timestamps):
    good, gappy = (i["transcript_id"] for i in items(client))
    query = f"headers={str(headers).lower()}&timestamps={str(timestamps).lower()}"
    single = client.get(f"/api/transcripts/{gappy}/download?{query}")
    assert "needs%20review" in single.headers["content-disposition"]
    assert "NEEDS REVIEW" in single.text.upper() and "No text for" in single.text
    assert "NEEDS REVIEW" not in client.get(f"/api/transcripts/{good}/download?{query}").text.upper()

    batch_zip = unzip(client.get(f"/api/batches/{client.batch['id']}/export?{query}"))
    library_zip = unzip(client.post("/api/transcripts/export", json={
        "ids": [good, gappy], "headers": headers, "timestamps": timestamps}))
    for files in (batch_zip, library_zip):
        assert "Gappy talk [needs review].txt" in files and "Complete talk.txt" in files
        assert files["Gappy talk [needs review].txt"] == single.text
        assert "Gappy talk [needs review].txt" in files["review_warnings.txt"]
        assert "No text for" in files["review_warnings.txt"]
        assert "Complete talk" not in files["review_warnings.txt"]
    report = json.loads(batch_zip["batch_report.json"])
    assert [(v["quality"], v["method"]) for v in report["videos"]] == [
        ("completed", "manual_captions"), ("needs_review", "manual_captions")]
    assert any("No text for" in w for w in report["warnings"][GAPPY])


def test_q5_needs_review_transcripts_can_be_left_out_and_are_listed(client):
    files = unzip(client.get(f"/api/batches/{client.batch['id']}/export?include_review=false"))
    assert not any("Gappy talk [needs review].txt" == name for name in files)
    assert "Gappy talk" in files["review_warnings.txt"] and "not included" in files["review_warnings.txt"]
    library = unzip(client.post("/api/transcripts/export", json={
        "ids": [i["transcript_id"] for i in items(client)], "include_review": False}))
    assert sorted(library) == ["Complete talk.txt", "review_warnings.txt"]


def test_q5_header_states_what_was_and_was_not_checked():
    transcript = {"title": "t", "url": "u", "language": "en", "method": "manual_captions", "text": "hello",
                  "segments": [], "quality": "completed", "warnings": []}
    assert "Review status: Automated checks passed; accuracy is not guaranteed" in format_txt(transcript)
    assert "not compared with the audio" in format_txt(transcript)
    tail = ("Human verification: unchecked\nCompleteness: caption timing only; the text was not compared with the audio\n")
    assert format_txt(transcript, headers=False) == (
        "Review status: Automated checks passed; accuracy is not guaranteed\n" + tail +
        "Method: Original captions\n\nhello\n")
    review = {**transcript, "quality": "needs_review", "warnings": ["Something to check."]}
    assert format_txt(review, headers=False) == (
        "Review status: NEEDS REVIEW\n" + tail + "Warning: Something to check.\nMethod: Original captions\n\nhello\n")


def test_q3_the_source_captions_can_be_downloaded(client):
    ident = items(client)[1]["transcript_id"]
    source = client.get(f"/api/transcripts/{ident}/source")
    assert source.status_code == 200 and len(json.loads(source.text)["events"]) == 51
    assert "source" not in client.get(f"/api/transcripts/{ident}").json()


def test_q1_a_missing_minute_is_noticed_in_a_long_recording():
    """Measured on real audio: 10 s or more of untranscribed speech must not depend on the total length."""
    found = segments(captions(600, drop=range(50, 53)))  # 12 s of text gone from ten minutes
    report = assess(found, 600, "en", "whisper", speech=[[0.0, 600.0]])
    assert report.quality == "needs_review", report.warnings


def test_q4_a_segment_stretched_over_silence_is_not_an_alarm_when_speech_was_checked():
    found = [Segment(0, 4, "the first part of the talk"), Segment(4, 80, "and then we start again"),
             Segment(80, 84, "with the second part of the talk")]
    report = assess(found, 84, "en", "whisper", speech=[[0.0, 12.0], [79.0, 84.0]])
    assert report.quality == "completed", report.warnings
