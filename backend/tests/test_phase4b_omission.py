"""Q1: detected speech without text, when recognition stretches a line across a pause."""
from transcriball.captions import Segment
from transcriball.quality import assess

LINE = "one two three four five six seven eight nine ten eleven twelve"


def uncovered(segments, speech, duration=200.0):
    return assess(segments, duration, "en", "whisper", speech=speech).metrics["uncovered_speech"]


def test_a_line_that_starts_before_a_long_pause_still_accounts_for_the_speech_after_it():
    speech = [[1, 10], [50, 61]]
    assert uncovered([Segment(1, 10, LINE), Segment(10, 61, LINE)], speech, 62) == []


def test_a_line_cannot_account_for_more_speech_than_its_words_take():
    missed = uncovered([Segment(0, 100, LINE)], [[0, 100]], 100)
    assert missed == [[18.0, 100]]  # twelve words allow 18 s


def test_speech_outside_a_lines_own_time_is_not_accounted_for():
    assert uncovered([Segment(0, 10, LINE)], [[0, 10], [30, 40]], 40) == [[30, 40]]
