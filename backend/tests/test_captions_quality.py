import json

from fakes import json3
from transcriball.captions import Segment, clean_segments, parse_json3, parse_vtt, to_text
from transcriball.quality import assess
from transcriball.youtube import VideoInfo, select_tracks

ROLLING_VTT = """WEBVTT
Kind: captions

00:00:00.000 --> 00:00:02.000 align:start position:0%
\x20
hello<00:00:00.500><c> everyone</c>

00:00:02.000 --> 00:00:04.000
hello everyone
welcome to the show

00:00:04.000 --> 00:00:06.000
welcome to the show
today we cook rice

00:00:06.000 --> 00:00:08.000
today we cook rice
and &amp; beans

00:00:08.000 --> 00:00:09.000
and &amp; beans
"""


def test_json3_parsing_and_cleanup():
    raw = json.dumps({"events": [
        {"tStartMs": 0, "dDurationMs": 100},
        {"tStartMs": 0, "dDurationMs": 2000, "segs": [{"utf8": "Hel"}, {"utf8": "lo\nthere\u200b"}]},
        {"tStartMs": 1500, "segs": [{"utf8": "\n"}]},
        {"tStartMs": 2000, "dDurationMs": 1000, "segs": [{"utf8": "<b>friend</b>"}]},
    ]})
    segments = clean_segments(parse_json3(raw), "en")
    assert [s.text for s in segments] == ["Hello there", "friend"]
    assert segments[1].start == 2.0


def test_rolling_vtt_captions_are_deduplicated():
    segments = clean_segments(parse_vtt(ROLLING_VTT), "en")
    assert to_text(segments, "en") == "hello everyone welcome to the show today we cook rice and & beans"


def test_genuine_repetition_is_preserved():
    segments = clean_segments([Segment(0, 1, "no"), Segment(2, 3, "no"), Segment(4, 5, "never")], "en")
    assert [s.text for s in segments] == ["no", "no", "never"]


def test_repeated_single_line_cues_are_not_mistaken_for_rolling_captions():
    chorus = [Segment(i * 2, i * 2 + 2, "sing it again") for i in range(8)]
    assert len(clean_segments(chorus, "en")) == 8


def test_sound_tags_removed_only_when_requested():
    segments = [Segment(0, 1, "[Music]"), Segment(1, 2, "[Applause] thank you")]
    assert [s.text for s in clean_segments(segments, "en", drop_sound_tags=True)] == ["thank you"]
    assert len(clean_segments(segments, "en")) == 2


def test_languages_without_spaces_are_joined_without_spaces():
    assert to_text([Segment(0, 1, "今日は"), Segment(1, 2, "晴れです")], "ja") == "今日は晴れです"


def test_paragraphs_split_on_long_pauses():
    assert to_text([Segment(0, 1, "First."), Segment(30, 31, "Second.")], "en") == "First.\n\nSecond."


def test_quality_accepts_good_captions():
    report = assess(clean_segments(parse_json3(json3(600))), 600, "en", "captions")
    assert report.verdict == "ok", report.warnings


def test_quality_rejects_empty_and_sound_only():
    assert assess([], 60, "en", "captions").verdict == "unusable"
    assert assess([Segment(0, 1, "[Music]"), Segment(1, 2, "♪")], 60, "en", "captions").verdict == "unusable"


def test_quality_rejects_truncated_captions_but_only_flags_whisper():
    segments = clean_segments(parse_json3(json3(600, until=0.3)))
    assert assess(segments, 600, "en", "captions").verdict == "unusable"
    assert assess(segments, 600, "en", "whisper").verdict == "warning"


def test_quality_rejects_corrupted_and_looping_text():
    broken = [Segment(i, i + 1, "Ã© Ã¨ â€™ \ufffd\ufffd") for i in range(5)]
    assert assess(broken, 20, "fr", "captions").verdict == "unusable"
    loop = [Segment(i * 2, i * 2 + 2, "thank you for watching this video") for i in range(40)]
    assert assess(loop, 80, "en", "whisper").verdict == "unusable"


def test_quality_accepts_accents_and_other_scripts():
    for language, text in [("pt", "SÃO PAULO é uma cidade"), ("hi", "आज मौसम बहुत अच्छा है"),
                           ("th", "วันนี้อากาศดีมาก"), ("ar", "الطقس جميل اليوم")]:
        assert assess([Segment(0, 3, text)], 20, language, "captions").verdict == "ok", language


def test_low_confidence_segments_are_reported():
    report = assess([Segment(0, 2, "maybe this", ["low_confidence"])], 10, "en", "whisper")
    assert report.verdict == "warning" and report.metrics["low_confidence_segments"] == 1


def _formats(url="https://www.youtube.com/api/timedtext?v=x", **extra):
    return [{"ext": "json3", "url": url, **extra}]


def test_track_priority_and_no_translations():
    info = VideoInfo("x", "t", language="fr", manual={"en": _formats(), "fr": _formats()},
                     automatic={"fr-orig": _formats(), "en": _formats("https://www.youtube.com/a?tlang=en")})
    assert [(t.kind, t.language) for t in select_tracks(info)] == [("manual", "fr"), ("auto", "fr")]
    # Asking for a language that only exists as a translation yields nothing.
    assert [t.kind for t in select_tracks(info, "de")] == []


def test_translated_auto_captions_are_never_used():
    info = VideoInfo("x", "t", language="es",
                     automatic={"es": _formats("https://www.youtube.com/a?lang=en&tlang=es")})
    assert select_tracks(info) == []


def test_playlist_caption_entries_and_live_chat_are_ignored():
    info = VideoInfo("x", "t", language="en", manual={"live_chat": _formats()},
                     automatic={"en": _formats(protocol="m3u8_native")})
    assert select_tracks(info) == []


def test_unknown_language_with_several_manual_tracks_is_not_guessed():
    info = VideoInfo("x", "t", manual={"en": _formats(), "de": _formats()})
    assert select_tracks(info) == []
    assert [t.language for t in select_tracks(info, "de")] == ["de"]
    only = VideoInfo("x", "t", manual={"de": _formats()})
    assert select_tracks(only)[0].note
