import pytest

from transcriball.urls import InvalidURL, extract_video_id, parse_csv, parse_text

ID = "Demo1aBcD02"


@pytest.mark.parametrize("url", [
    f"https://www.youtube.com/watch?v={ID}",
    f"http://youtube.com/watch?v={ID}&t=42s&list=PL123",
    f"https://m.youtube.com/watch?feature=share&v={ID}",
    f"https://music.youtube.com/watch?v={ID}",
    f"https://youtu.be/{ID}?si=abc",
    f"youtu.be/{ID}",
    f"www.youtube.com/shorts/{ID}",
    f"https://www.youtube.com/shorts/{ID}?feature=share",
    f"https://www.youtube.com/live/{ID}",
    f"https://www.youtube.com/embed/{ID}",
    f"https://www.youtube-nocookie.com/embed/{ID}",
    f"  <https://youtu.be/{ID}>  ",
])
def test_supported_forms_normalise_to_the_same_id(url):
    assert extract_video_id(url) == ID


@pytest.mark.parametrize("url", [
    "", "hello", f"https://vimeo.com/{ID}", f"https://youtube.com.evil.test/watch?v={ID}",
    f"https://youtube.com@evil.test/watch?v={ID}", f"https://evil.test/?u=https://youtu.be/{ID}",
    f"ftp://youtube.com/watch?v={ID}", f"https://youtube.com:8080/watch?v={ID}",
    "https://youtube.com/watch?v=short", "https://youtube.com/watch", "https://www.youtube.com/playlist?list=PL1",
    "https://www.youtube.com/@channel", f"javascript://youtube.com/watch?v={ID}",
    f"https://youtube.com/watch?v={ID}extra", "https://youtu.be/../../etc",
])
def test_rejected_urls(url):
    with pytest.raises(InvalidURL):
        extract_video_id(url)


def test_duplicates_are_detected_by_video_id_not_by_text():
    parsed = parse_text(f"# my list\nhttps://youtu.be/{ID}\n\nhttps://www.youtube.com/watch?v={ID}&t=1\n"
                        f"https://youtube.com/shorts/{ID}\nnot a link\n")
    assert [v["video_id"] for v in parsed.valid] == [ID]
    assert parsed.valid[0]["url"] == f"https://www.youtube.com/watch?v={ID}"
    assert parsed.duplicates == 2
    assert parsed.invalid == [{"line": 6, "value": "not a link", "reason": parsed.invalid[0]["reason"]}]


def test_several_links_on_one_line_and_byte_order_mark():
    parsed = parse_text(f"\ufeffhttps://youtu.be/{ID}, https://youtu.be/abcdefghijk")
    assert len(parsed.valid) == 2 and not parsed.invalid


def test_csv_takes_url_cells_and_ignores_headers_and_titles():
    parsed = parse_csv(f'title,url\n"A, quoted title",https://youtu.be/{ID}\nOther,https://example.com/x\n')
    assert [v["video_id"] for v in parsed.valid] == [ID]
    assert len(parsed.invalid) == 1
