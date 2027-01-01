"""Mocked providers: no network, no models."""
import json
import threading
from pathlib import Path

from transcriball.captions import Segment
from transcriball.errors import Cancelled
from transcriball.youtube import VideoInfo

WORDS = ("today we look at how a small team plans its work and why clear notes matter when the "
         "schedule changes without much warning during a long busy week").split()


def video_id(n: int) -> str:
    return f"vid{n:08d}"


def json3(duration: float = 60, until: float = 1.0) -> str:
    """Varied, plausible captions: one 8-word cue every 4 seconds."""
    events = []
    for index in range(int(duration * until / 4)):
        words = [WORDS[(index * 7 + k * (index % 5 + 1)) % len(WORDS)] for k in range(8)]
        events.append({"tStartMs": index * 4000, "dDurationMs": 4000, "segs": [{"utf8": " ".join(words)}]})
    return json.dumps({"events": events})


def track(vid: str, kind: str, lang: str = "en") -> list[dict]:
    return [{"ext": "json3", "url": f"https://www.youtube.com/api/timedtext?v={vid}&lang={lang}&kind={kind}"}]


class FakeProvider:
    def __init__(self):
        self.captions: dict[str, str] = {}  # url -> payload
        self.videos: dict[str, VideoInfo] = {}
        self.errors: dict[str, list[Exception]] = {}  # video_id -> raised one per metadata call
        self.metadata_calls: list[str] = []
        self.downloads: list[Path] = []

    def add(self, vid: str, *, title=None, manual=True, auto=False, duration=60, until=1.0, live=None):
        info = VideoInfo(vid, title or f"Title {vid}", duration, "en", live)
        if manual:
            info.manual["en"] = track(vid, "manual")
            self.captions[info.manual["en"][0]["url"]] = json3(duration, until)
        if auto:
            info.automatic["en-orig"] = track(vid, "asr")
            self.captions[info.automatic["en-orig"][0]["url"]] = json3(duration)
        self.videos[vid] = info
        return info

    def fetch_metadata(self, vid):
        self.metadata_calls.append(vid)
        if self.errors.get(vid):
            raise self.errors[vid].pop(0)
        if vid not in self.videos:
            self.add(vid)
        return self.videos[vid]

    def fetch_caption(self, caption_track):
        return self.captions[caption_track.url]

    def download_audio(self, vid, directory, on_progress, should_cancel):
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "audio.webm"
        path.write_bytes(b"fake audio")
        on_progress(1.0)
        self.downloads.append(path)
        return path


class FakeEngine:
    def __init__(self):
        self.downloaded = True
        self.calls: list[dict] = []
        self.error: Exception | None = None
        self.text: str | None = None  # if set, Whisper "hears" this over and over
        self.block: threading.Event | None = None  # transcribe waits until set or cancelled
        self.started = threading.Event()

    def is_downloaded(self, model):
        return self.downloaded

    def models(self):
        return [{"name": "small", "size_mb": 485, "note": "", "downloaded": self.downloaded,
                 "status": None, "error": None, "downloaded_mb": None}]

    def start_download(self, model):
        if model != "small":
            raise ValueError("Unknown model")

    def transcribe(self, audio, *, model, language, on_progress, should_cancel, **options):
        self.calls.append({"model": model, "language": language, **options})
        self.started.set()
        while self.block and not self.block.wait(0.01):
            if should_cancel():
                raise Cancelled
        if should_cancel():
            raise Cancelled
        if self.error:
            raise self.error
        on_progress(0.5, language or "en")
        events = json.loads(json3(60))["events"]
        segments = [Segment(e["tStartMs"] / 1000, e["tStartMs"] / 1000 + 4, e["segs"][0]["utf8"]) for e in events]
        if self.text:
            segments = [Segment(i * 4, i * 4 + 4, self.text) for i in range(15)]
        return {"segments": segments, "language": language or "en", "duration": 60.0, "warnings": [],
                "device": "cpu", "compute_type": "int8",
                "evidence": {"model_revision": getattr(self, "model_revision", lambda _: None)(model)}}
