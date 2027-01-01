"""Regression tests for audit findings Q2 (provenance and track fallback) and Q3 (destructive cleanup)."""
import json

import pytest

from fakes import json3, video_id
from transcriball import youtube
from transcriball.captions import Segment, clean_segments, parse_json3, parse_vtt
from transcriball.errors import PipelineError
from transcriball.export import format_txt
from transcriball.youtube import CaptionTrack, VideoInfo, YouTubeProvider, select_tracks


def texts(segments, **options):
    return [s.text for s in clean_segments(segments, "en", **options)]


# Q3: cleanup must not remove speech ----------------------------------------------------------------
def test_q3_repeated_statements_in_separate_multiline_cues_are_kept():
    date = "the meeting is on 12 March"
    cues = [Segment(0, 2, f"listen carefully\n{date}"), Segment(5, 7, f"{date}\nI will say it once more"),
            Segment(10, 12, "I will say it once more\nat 14 Baker Street"),
            Segment(15, 17, "at 14 Baker Street\nflat 3")]
    assert texts(cues) == [" ".join(c.text.split("\n")) for c in cues]


def test_q3_call_and_response_without_timing_tags_is_kept():
    cues = [Segment(i * 2, i * 2 + 2, "are you ready\nwe are ready") for i in range(5)]
    assert texts(cues) == ["are you ready we are ready"] * 5


def test_q3_a_repeated_line_inside_real_rolling_captions_is_kept():
    vtt = """WEBVTT

00:00:00.000 --> 00:00:02.000
no<00:00:00.500><c> way</c>

00:00:02.000 --> 00:00:04.000
no way
no<00:00:02.500><c> way</c>

00:00:04.000 --> 00:00:06.000
no way
said<00:00:04.500><c> twice</c>

00:00:06.000 --> 00:00:07.000
said twice
"""
    assert texts(parse_vtt(vtt)) == ["no way", "no way", "said twice"]


@pytest.mark.parametrize("line", [
    "Unit [A-17] is ready",
    "Send it to (room 12) before [3 May 2026]",
    "The dose is (two point five) milligrams",
    "She said [the director] agreed",
    "Wait <5 seconds> before pressing",
    "Family 👨‍👩‍👧 night",
])
def test_q3_identifiers_numbers_and_literal_symbols_survive_auto_cleanup(line):
    assert texts([Segment(0, 3, line)], drop_sound_tags=True) == [line]


def test_q3_escaped_markup_is_text_and_real_markup_is_not():
    vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n<v Ann>press &lt;Enter&gt;</v> <i>now</i>\n"
    assert texts(parse_vtt(vtt)) == ["press <Enter> now"]


def test_q3_overlapping_repeats_with_their_own_start_are_kept():
    cues = [Segment(0, 5, "yes"), Segment(1, 6, "yes"), Segment(2, 7, "yes")]
    assert texts(cues) == ["yes"] * 3
    assert texts([Segment(0, 5, "yes"), Segment(0, 5, "yes")]) == ["yes"]  # the same cue delivered twice


def test_q3_json3_append_events_keep_their_text():
    raw = json.dumps({"events": [
        {"tStartMs": 0, "dDurationMs": 4000, "segs": [{"utf8": "the total is"}]},
        {"tStartMs": 2000, "dDurationMs": 10, "aAppend": 1, "segs": [{"utf8": "\n"}]},
        {"tStartMs": 2000, "dDurationMs": 4000, "aAppend": 1, "segs": [{"utf8": "417"}]},
    ]})
    assert texts(parse_json3(raw)) == ["the total is", "417"]


def test_q3_removing_a_sound_cue_does_not_stretch_the_line_before_it():
    cleaned = clean_segments([Segment(0, 2, "hello"), Segment(2, 90, "[Music]")], "en", drop_sound_tags=True)
    assert [(s.text, s.end) for s in cleaned] == [("hello", 2)]


async def test_q3_the_source_captions_are_kept_for_inspection(harness):
    harness.provider.add(video_id(0), manual=False, auto=True)
    batch = harness.batch()
    await harness.drain()
    source = harness.db.transcript_source(harness.item(batch)["transcript_id"])
    assert source == harness.provider.captions[harness.provider.videos[video_id(0)].automatic["en-orig"][0]["url"]]


# Q2: provenance ------------------------------------------------------------------------------------
def formats(url="https://www.youtube.com/api/timedtext?v=x", ext="json3"):
    return [{"ext": ext, "url": url}]


def french_video():
    return VideoInfo("x", "t", language="fr", manual={"en": formats("https://www.youtube.com/manual-en")},
                     automatic={"fr-orig": formats("https://www.youtube.com/auto-fr")})


def test_q2_captions_in_another_language_than_spoken_are_not_called_original():
    [track] = select_tracks(french_video(), "en")
    assert track.provenance == "unverified" and "translation" in track.note
    transcript = {"title": "t", "url": "u", "language": "en", "method": "manual_captions", "text": "hi",
                  "segments": [], "quality": "needs_review", "warnings": [track.note],
                  "evidence": {"provenance": track.provenance}}
    assert "Original captions" not in format_txt(transcript)
    assert "original language not confirmed" in format_txt(transcript)
    assert [t.provenance for t in select_tracks(french_video())] == ["original"]


def test_q2_known_machine_translations_are_rejected_in_manual_tracks_too():
    info = VideoInfo("x", "t", language="es",
                     manual={"es": formats("https://www.youtube.com/a?lang=en&tlang=es")})
    assert select_tracks(info) == []


def test_q2_every_supported_format_is_offered():
    info = VideoInfo("x", "t", language="en",
                     manual={"en": formats("https://www.youtube.com/j") + formats("https://www.youtube.com/v", "vtt")})
    [track] = select_tracks(info)
    assert (track.fmt, [a[0] for a in track.alternates]) == ("json3", ["vtt"])


def fetch_by_url(harness, outcomes):
    """Serve captions by URL fragment; an exception instance is raised."""
    seen = []

    def fetch(track: CaptionTrack):
        seen.append(track.url)
        for needle, outcome in outcomes.items():
            if needle in track.url:
                if isinstance(outcome, Exception):
                    raise outcome
                return outcome
        raise AssertionError(track.url)

    harness.provider.fetch_caption = fetch
    return seen


@pytest.mark.parametrize("failure", [
    PipelineError("unknown", "HTTP Error 500 for this track"),
    PipelineError("unavailable", "HTTP Error 404"),
    "{not json",
])
async def test_q2_a_broken_preferred_track_falls_back_to_the_original_auto_captions(harness, failure):
    harness.provider.add(video_id(0), auto=True)
    fetch_by_url(harness, {"kind=manual": failure, "kind=asr": json3(60)})
    batch = harness.batch()
    await harness.drain()
    assert (harness.item(batch)["status"], harness.item(batch)["method"]) == ("completed", "auto_captions")


async def test_q2_a_broken_json3_document_falls_back_to_vtt(harness):
    info = harness.provider.add(video_id(0))
    info.manual["en"].append({"ext": "vtt", "url": "https://www.youtube.com/api/timedtext?fmt=vtt"})
    vtt = "WEBVTT\n" + "".join(f"\n00:00:{i * 4:02d}.000 --> 00:00:{i * 4 + 4:02d}.000\nthis is spoken line {i} here\n"
                               for i in range(14))
    fetch_by_url(harness, {"fmt=vtt": vtt, "kind=manual": "{broken"})
    batch = harness.batch()
    await harness.drain()
    assert (harness.item(batch)["status"], harness.item(batch)["method"]) == ("completed", "manual_captions")


@pytest.mark.parametrize("category", ["rate_limited", "bot_check", "restricted"])
async def test_q2_stop_signals_are_not_worked_around(harness, category):
    harness.provider.add(video_id(0), auto=True)
    seen = fetch_by_url(harness, {"kind=manual": PipelineError(category), "kind=asr": json3(60)})
    batch = harness.batch(audio_authorized=True)
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))
    await harness.pipeline.process("captions", harness.pipeline.claim("captions"))
    assert len(seen) == 1 and not harness.provider.downloads
    assert harness.item(batch)["status"] != "completed"


async def test_q2_complete_auto_captions_beat_manual_captions_with_a_hole(harness):
    harness.provider.add(video_id(0), auto=True, duration=300)
    events = json.loads(json3(300))["events"]
    fetch_by_url(harness, {"kind=manual": json.dumps({"events": events[:25] + events[49:]}), "kind=asr": json3(300)})
    batch = harness.batch()
    await harness.drain()
    item = harness.item(batch)
    assert item["method"] == "auto_captions"
    assert harness.db.transcript(item["transcript_id"])["quality"] == "completed"


class _Response:
    def __init__(self, data, headers=None):
        self.data, self.headers = data, headers or {}

    def read(self, amount):
        chunk, self.data = self.data[:amount], self.data[amount:]
        return chunk


@pytest.mark.parametrize("response,category", [
    (_Response(b"x" * 101), "captions_incomplete"),
    (_Response(b"WEBVTT", {"Content-Length": "500"}), "network"),
])
def test_q2_oversized_and_truncated_downloads_are_refused(monkeypatch, response, category):
    import yt_dlp

    class Downloader:
        def __init__(self, options): pass
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def urlopen(self, url): return response

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Downloader)
    monkeypatch.setattr(youtube, "MAX_CAPTION_BYTES", 100)
    with pytest.raises(PipelineError) as caught:
        YouTubeProvider().fetch_caption(CaptionTrack("manual", "en", "vtt", "https://www.youtube.com/x"))
    assert caught.value.category == category


def test_q3_a_space_only_line_inside_a_cue_does_not_drop_its_words():
    vtt = "WEBVTT\n\n00:00:00.000 --> 00:00:02.000\n \nwords<00:00:00.500><c> after a pause</c>\n"
    assert texts(parse_vtt(vtt)) == ["words after a pause"]
    srt = "1\n00:00:00,000 --> 00:00:01,000\none\n \n2\n00:00:01,000 --> 00:00:02,000\ntwo\n"
    assert texts(parse_vtt(srt)) == ["one", "two"]


def test_auto_dub_is_not_the_spoken_language_even_when_listed_first():
    info = VideoInfo("x", "t", language="fr-FR",
                     automatic={"en-orig": formats(), "fr": formats("https://www.youtube.com/a?tlang=fr"),
                                "fr-orig": formats("https://www.youtube.com/a?lang=fr")})
    assert [t.language for t in select_tracks(info)] == ["fr"]
    assert select_tracks(info, "en") == []
    info.language = None
    assert select_tracks(info) == []
