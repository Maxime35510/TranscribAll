"""S1-S5 and what was left of S2."""
import asyncio
import hashlib
import importlib.metadata
import json
import logging
import re
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fakes import FakeEngine, FakeProvider, video_id
from test_api import BASE
from transcriball import netguard, whisper_engine
from transcriball.errors import PipelineError
from transcriball.main import create_app
from transcriball.pipeline import RateGate
from transcriball.redact import RedactingFormatter, redact
from transcriball.urls import parse_csv, parse_text
from transcriball.youtube import audio_only_format, CaptionTrack, YouTubeProvider


# S1 ---------------------------------------------------------------------------------------------
class Redirect(BaseHTTPRequestHandler):
    target = ""
    hits: list = []

    def do_GET(self):
        type(self).hits.append(self.path)
        if self.path == "/start":
            self.send_response(302)
            self.send_header("Location", self.target)
        else:
            self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture
def server():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Redirect)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    Redirect.hits = []
    yield server
    server.shutdown()


def fetch(url):
    from yt_dlp import YoutubeDL
    with YoutubeDL({"quiet": True, "no_warnings": True}) as ydl:
        return ydl.urlopen(url).read()


def test_s1_private_destinations_are_refused_by_yt_dlps_own_transport(server):
    url = f"http://127.0.0.1:{server.server_port}/other"
    with netguard.guarded():
        with pytest.raises(Exception, match="private or local address"):
            fetch(url)
    assert Redirect.hits == []
    fetch(url)  # outside a guarded block nothing changes
    assert Redirect.hits == ["/other"]


def test_s1_a_redirect_is_checked_like_the_first_request(server, monkeypatch):
    # 127.0.0.1 stands for a public server here, 127.0.0.2 for a private one.
    monkeypatch.setattr(netguard, "_is_public", lambda address: address == "127.0.0.1")
    Redirect.target = f"http://127.0.0.2:{server.server_port}/secret"
    with netguard.guarded():
        with pytest.raises(Exception, match="127.0.0.2"):
            fetch(f"http://127.0.0.1:{server.server_port}/start")
    assert Redirect.hits == ["/start"]


def test_s1_captions_may_only_be_connected_to_on_youtube(monkeypatch):
    answers = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("142.250.0.1", 443))]
    monkeypatch.setattr(netguard, "_resolve", lambda *a, **k: answers)
    with netguard.guarded(youtube_only=True):
        assert socket.getaddrinfo("www.youtube.com", 443) == answers
        for host, port in (("www.youtube.com", 80), ("youtube.com.evil.test", 443), ("example.com", 443)):
            with pytest.raises(netguard.BlockedDestination):
                socket.getaddrinfo(host, port)
    assert socket.getaddrinfo("example.com", 80) == answers
    for url in ("http://www.youtube.com/x", "https://user@www.youtube.com/x", "https://www.youtube.com:8443/x",
                "https://notyoutube.com/x", "https://[::1]/x", "https://www.youtube.com:abc/"):
        assert not netguard.allowed_url(url), url
        with pytest.raises(PipelineError):
            YouTubeProvider().fetch_caption(CaptionTrack("manual", "en", "json3", url))


def test_s5_the_audio_format_requires_audio_only():
    from yt_dlp.utils import ExtractorError
    from yt_dlp import YoutubeDL

    def chosen(formats):
        info = {"id": "x", "title": "t", "formats": formats, "extractor": "test", "webpage_url": "https://x"}
        with YoutubeDL({"quiet": True, "format": audio_only_format, "simulate": True}) as ydl:
            return ydl.process_ie_result(info, download=False)["format_id"]

    muxed = {"format_id": "muxed", "url": "https://x/1", "ext": "mp4", "vcodec": "avc1", "acodec": "aac",
             "height": 144, "tbr": 100}
    audio = {"format_id": "audio", "url": "https://x/2", "ext": "webm", "vcodec": "none", "acodec": "opus",
             "abr": 130, "tbr": 130}
    video = {"format_id": "video", "url": "https://x/3", "ext": "mp4", "vcodec": "avc1", "acodec": "none",
             "height": 1080, "tbr": 2000}
    assert chosen([muxed, video, audio]) == "audio"
    french = {**audio, "format_id": "fr", "language": "fr-FR", "format_note": "French original"}
    dub = {**audio, "format_id": "en", "language": "en-US", "format_note": "dubbed-auto (default)", "abr": 256}
    assert chosen([french, dub]) == "fr"
    for unsupported in ([dub], [muxed, video], [muxed], [video], [{**audio, "vcodec": None}]):
        with pytest.raises(ExtractorError, match="Requested format is not available"):
            chosen(unsupported)


def test_audio_only_failure_is_actionable(tmp_path, monkeypatch):
    from yt_dlp import YoutubeDL

    def reject(self, urls):
        assert self.params["format"] == audio_only_format and self.params["check_formats"] is False
        raise ValueError("Requested format is not available")

    monkeypatch.setattr(YoutubeDL, "download", reject)
    with pytest.raises(PipelineError) as error:
        YouTubeProvider().download_audio("vid00000001", tmp_path, lambda *_: None, lambda: False)
    assert error.value.category == "audio_unavailable"
    assert "audio-only" in error.value.detail


async def test_download_rechecks_recorded_consent(harness):
    batch = harness.batch()
    harness.db.execute("UPDATE items SET status='audio_queued' WHERE batch_id=?", (batch,))
    await harness.drain()
    assert harness.item(batch)["error_category"] == "audio_not_authorized"
    assert harness.provider.downloads == []


# S3 ---------------------------------------------------------------------------------------------
@pytest.fixture
def client(tmp_path):
    app = create_app(database=tmp_path / "s.db", provider=FakeProvider(), engine=FakeEngine(), dist=tmp_path,
                     idle_seconds=0.005)
    with TestClient(app, base_url=BASE) as test_client:
        yield test_client


def status(client, method="post", path="/api/parse", **headers):
    body = {"json": {"text": "x"}} if method == "post" else {}
    return getattr(client, method)(path, headers={k.replace("_", "-"): v for k, v in headers.items()},
                                   **body).status_code


def test_s3_only_this_machines_own_pages_may_ask(client):
    same = "http://127.0.0.1:8765"
    assert status(client) == 200 and status(client, origin=same, sec_fetch_site="same-origin") == 200
    for origin in ("null", "http://[::1", "https://127.0.0.1:8765", "http://127.0.0.1:3000",
                   "http://127.0.0.1:8765.evil.test", "http://127.0.0.1:8765/path", "http://user@127.0.0.1:8765",
                   "http://localhost:8765"):
        assert status(client, origin=origin) == 403, origin
    for host in ("evil.test", "127.0.0.1.evil.test", "127.0.0.1:abc", "127.0.0.1:99999", "user@127.0.0.1",
                 "127.0.0.1/x", "[::1", ""):
        assert status(client, "get", "/api/health", host=host) == 403, host
    assert status(client, sec_fetch_site="cross-site") == 403
    assert status(client, sec_fetch_site="same-site") == 403  # another port of this machine
    assert status(client, "get", "/api/health", sec_fetch_site="cross-site") == 403
    assert status(client, "get", "/", sec_fetch_site="cross-site") != 403  # following a link to the app


def test_s3_websockets_follow_the_same_rules(client):
    with client.websocket_connect("/api/ws", headers={"origin": "http://127.0.0.1:8765", "host": "127.0.0.1:8765"}):
        pass
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws", headers={"origin": "http://evil.test"}):
            pass


# S4 ---------------------------------------------------------------------------------------------
def test_s4_an_oversized_request_is_refused_while_it_arrives(client):
    from transcriball.main import MAX_BODY_BYTES
    assert client.post("/api/parse", content=b"x" * (MAX_BODY_BYTES + 1)).status_code == 413

    def chunks():  # no Content-Length: counted as it comes in
        for _ in range(MAX_BODY_BYTES // 65536 + 2):
            yield b"x" * 65536

    response = client.post("/api/batches", content=chunks(), headers={"content-type": "application/json"})
    assert response.status_code == 413
    assert client.get("/api/health").status_code == 200


def test_s4_a_malformed_csv_is_an_ordinary_error(client):
    text = "url\n\"" + "a" * 200_000 + "\"\n"
    with pytest.raises(ValueError):
        parse_csv(text)
    response = client.post("/api/parse", json={"text": text, "format": "csv"})
    assert response.status_code == 400 and "CSV" in response.json()["detail"]


def test_s4_secrets_and_paths_are_removed():
    text = ("ERROR: unable to open C:\\Users\\Jane Doe\\AppData\\temp\\12-3\\audio.webm; "
            "https://jane:hunter2@rr3.googlevideo.com/videoplayback?expire=1&sig=ABC "
            "token=hf_abcdef https://www.youtube.com/watch?v=Demo1aBcD02&t=1 /home/jane/file\n"
            "Cookie: SID=abc123\nAuthorization=Bearer xyz")
    clean = redact(text)
    for secret in ("Jane", "jane", "hunter2", "sig=ABC", "abc123", "Bearer xyz", "hf_abcdef", "AppData"):
        assert secret not in clean, secret
    assert "audio.webm" in clean and "watch?v=Demo1aBcD02" in clean and "rr3.googlevideo.com" in clean
    parsed = parse_text("https://user:pw@youtube.com/watch?v=Demo1aBcD02\nC:\\Users\\jane\\list.txt")
    assert "pw" not in json.dumps(parsed.invalid) and "jane" not in json.dumps(parsed.invalid)


def test_s4_logged_tracebacks_are_redacted():
    try:
        raise OSError("cannot open C:\\Users\\jane\\secret\\x.bin")
    except OSError:
        record = logging.LogRecord("x", logging.ERROR, "f", 1, "failed for %s",
                                   ("https://jane:pw@example.com/a?sig=1",), sys.exc_info())
    logged = RedactingFormatter("%(message)s").format(record)
    assert "jane" not in logged and "sig=1" not in logged and "x.bin" in logged and "Traceback" in logged


async def test_s4_stored_errors_are_redacted(harness):
    harness.provider.errors[video_id(0)] = [RuntimeError("cannot read C:\\Users\\jane\\secret\\x.bin")]
    batch = harness.batch()
    await harness.drain()
    item = harness.item(batch)
    history = harness.db.all("SELECT detail FROM attempts")
    assert "jane" not in item["error_detail"] + history[0]["detail"] and "x.bin" in item["error_detail"]


# S5 ---------------------------------------------------------------------------------------------
async def test_s5_a_parallel_success_does_not_erase_throttling(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("transcriball.pipeline.time.monotonic", lambda: clock[0])
    gate = RateGate(cooldown_base=60)
    assert gate.rate_limited() == 1
    gate.succeeded(started=999.0)  # was already under way when the limit arrived
    clock[0] += 61
    assert gate.rate_limited() == 2 and gate.remaining() == 120
    clock[0] += 121
    for _ in range(4):
        gate.succeeded(started=clock[0])
    assert gate.hits == 2  # not yet
    gate.succeeded(started=clock[0])
    assert gate.hits == 1  # one step down, not back to nothing


async def test_s5_resume_keeps_the_history_and_requests_are_always_spaced(harness):
    batch = harness.batch()
    harness.pipeline.gate.hits = 3
    harness.pipeline.pause(batch)
    harness.pipeline.resume(batch)
    assert harness.pipeline.gate.hits == 3
    from transcriball.pipeline import Pipeline
    assert Pipeline(harness.db, harness.provider, harness.engine, harness.tmp_path / "t").min_interval == 0.5


# S2 ---------------------------------------------------------------------------------------------
def test_s2_the_download_server_cannot_be_redirected_by_the_environment(monkeypatch):
    from huggingface_hub import constants
    monkeypatch.setenv("HF_ENDPOINT", "http://attacker.test")
    monkeypatch.setattr(constants, "ENDPOINT", "http://attacker.test")
    whisper_engine._private_hub()
    import os
    assert "HF_ENDPOINT" not in os.environ and constants.ENDPOINT == "https://huggingface.co"
    assert constants.HUGGINGFACE_CO_URL_TEMPLATE.startswith("https://huggingface.co/")


def model_folder(tmp_path, content=b"weights"):
    root = tmp_path / "models--x"
    folder = root / "snapshots" / "abc"
    folder.mkdir(parents=True)
    (root / "trees").mkdir()
    files = {"model.bin": content, "config.json": b"{}", "tokenizer.json": b"{}", "vocabulary.txt": b"a"}
    tree = {}
    for name, data in files.items():
        (folder / name).write_bytes(data)
        tree[name] = {"size": len(data), "blob_id": hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()}
    tree["model.bin"].update(lfs_size=len(content), lfs_sha256=hashlib.sha256(content).hexdigest(), blob_id="0" * 40)
    (root / "trees" / "abc.json").write_text(json.dumps({"format_version": 1, "files": tree}))
    return folder


def test_s2_model_files_are_compared_with_what_the_hub_published(tmp_path):
    folder = model_folder(tmp_path)
    assert whisper_engine.damaged_files(folder, hashes=True) == []
    (folder / "model.bin").write_bytes(b"weightz")  # same size, one byte changed
    assert whisper_engine.damaged_files(folder) == []
    assert whisper_engine.damaged_files(folder, hashes=True) == ["model.bin"]
    (folder / "model.bin").write_bytes(b"short")
    assert whisper_engine.damaged_files(folder) == ["model.bin"]
    (folder / "config.json").write_bytes(b"[]")
    assert set(whisper_engine.damaged_files(folder, hashes=True)) == {"model.bin", "config.json"}


def test_s2_without_published_hashes_nothing_is_claimed(tmp_path):
    folder = model_folder(tmp_path)
    (folder.parent.parent / "trees" / "abc.json").unlink()
    assert whisper_engine.damaged_files(folder, hashes=True) == []


# S6 ---------------------------------------------------------------------------------------------
def test_s6_the_pins_describe_the_environment_that_is_tested():
    root = Path(__file__).resolve().parents[1]
    pins = {}
    for name in ("constraints.txt", "constraints-ytdlp.txt"):
        for line in (root / name).read_text("utf-8").splitlines():
            if line and not line.startswith("#"):
                package, version = line.split("==")
                pins[package.lower().replace("_", "-")] = version
    for name in ("requirements.txt", "requirements-dev.txt", "requirements-gpu.txt"):
        for line in (root / name).read_text("utf-8").splitlines():
            package = re.match(r"[A-Za-z0-9_-]+", line.strip())
            if not package or line.startswith(("#", "-")):
                continue
            key = package.group(0).lower().replace("_", "-")
            assert key in pins, f"{key} is required but not pinned"
            try:
                assert importlib.metadata.version(key) == pins[key], key
            except importlib.metadata.PackageNotFoundError:
                assert name == "requirements-gpu.txt", key  # the GPU libraries are optional
