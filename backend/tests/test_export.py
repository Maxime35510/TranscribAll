import json
import zipfile

import pytest

from transcriball.export import build_zip, format_txt
from transcriball.filenames import assign_filenames, sanitize


@pytest.mark.parametrize("title,expected", [
    ('A: "Quoted" <Title>? *yes* | no/yes\\', "A Quoted Title yes no yes"),
    ("..\\..\\windows\\system32", "windows system32"),
    ("CON", "_CON"), ("nul.backup", "_nul.backup"), ("COM1", "_COM1"),
    ("trailing dots...   ", "trailing dots"),
    ("", "fallback"), ("???", "fallback"), (None, "fallback"),
    ("日本語のタイトル 🎉", "日本語のタイトル 🎉"),
    ("evil\u202egnp.exe", "evilgnp.exe"),
])
def test_sanitize(title, expected):
    assert sanitize(title, "fallback") == expected


def test_long_titles_are_truncated_by_utf16_length():
    name = sanitize("🎉" * 300)
    assert len(name.encode("utf-16-le")) // 2 <= 120


def test_duplicate_titles_get_video_ids_case_insensitively():
    names = assign_filenames([("Same", "aaaaaaaaaaa"), ("same", "bbbbbbbbbbb"), ("Other", "ccccccccccc")])
    assert names == ["Same [aaaaaaaaaaa].txt", "same [bbbbbbbbbbb].txt", "Other.txt"]
    assert len({n.casefold() for n in assign_filenames([("x" * 200, "aaaaaaaaaaa"), ("x" * 200, "bbbbbbbbbbb")])}) == 2


def test_reserved_archive_names_are_not_overwritten():
    assert assign_filenames([("failed_urls", "aaaaaaaaaaa")], ("failed_urls.txt",)) == ["failed_urls [aaaaaaaaaaa].txt"]


TRANSCRIPT = {"video_id": "aaaaaaaaaaa", "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa", "title": "Éléphant: été",
              "language": "fr", "method": "manual_captions", "text": "Bonjour à tous.",
              "segments": [{"start": 3661.2, "end": 3663, "text": "Bonjour à tous.", "flags": []}]}


def test_txt_format():
    assert format_txt(TRANSCRIPT) == (
        "Title: Éléphant: été\nSource: https://www.youtube.com/watch?v=aaaaaaaaaaa\nLanguage: fr\n"
        "Method: Original captions\nReview status: Automatic checks unknown\nHuman verification: unchecked\n"
        "Completeness: caption timing only; the text was not compared with the audio\n\nTRANSCRIPT\n\nBonjour à tous.\n")
    assert format_txt(TRANSCRIPT, headers=False, timestamps=True) == (
        "Review status: Automatic checks unknown\nHuman verification: unchecked\n"
        "Completeness: caption timing only; the text was not compared with the audio\n"
        "Method: Original captions\n\n[01:01:01] Bonjour à tous.\n")


def test_zip_contents_are_utf8_and_reimportable(tmp_path):
    path = tmp_path / "out.zip"
    names = build_zip(path, [TRANSCRIPT], failed_urls=["https://www.youtube.com/watch?v=bbbbbbbbbbb"],
                      invalid_lines=["bad\nline"], report={"ok": True})
    with zipfile.ZipFile(path) as archive:
        assert sorted(archive.namelist()) == sorted(names + ["failed_urls.txt", "batch_report.json"])
        assert "Bonjour à tous." in archive.read("Éléphant été.txt").decode("utf-8")
        failed = archive.read("failed_urls.txt").decode()
        report = json.loads(archive.read("batch_report.json"))
    assert failed.splitlines() == ["https://www.youtube.com/watch?v=bbbbbbbbbbb", "# invalid input: bad line"]
    assert report["files"] == {"aaaaaaaaaaa": "Éléphant été.txt"}
