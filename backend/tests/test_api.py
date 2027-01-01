import io
import time
import zipfile

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fakes import FakeEngine, FakeProvider, video_id
from transcriball.main import create_app

BASE = "http://127.0.0.1:8765"
LINKS = f"https://youtu.be/{video_id(0)}\nhttps://youtu.be/{video_id(0)}\nhttps://youtu.be/{video_id(1)}\nnope"


@pytest.fixture
def client(tmp_path):
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>app</html>")
    (tmp_path / "secret.txt").write_text("secret")
    provider = FakeProvider()
    provider.add(video_id(0), title="Weekly: plan? Éléphant")
    provider.add(video_id(1), manual=False)
    app = create_app(database=tmp_path / "api.db", provider=provider, engine=FakeEngine(), dist=dist,
                     idle_seconds=0.005, min_interval=0)
    with TestClient(app, base_url=BASE) as test_client:
        yield test_client


def finished(client, batch_id):
    for _ in range(500):
        batch = client.get(f"/api/batches/{batch_id}").json()
        if batch["status"] == "completed":
            return batch
        time.sleep(0.02)
    raise AssertionError("batch did not finish")


def test_import_process_export(client):
    client.put("/api/settings", json={"request_interval_seconds": 0})
    preview = client.post("/api/parse", json={"text": LINKS}).json()
    assert (preview["valid_count"], preview["duplicates"], preview["invalid_count"]) == (2, 1, 1)

    created = client.post("/api/batches", json={"text": LINKS, "name": "My list"})
    assert created.status_code == 201
    batch = finished(client, created.json()["id"])
    assert (batch["stats"]["completed"], batch["stats"]["failed"]) == (1, 1)

    items = client.get(f"/api/batches/{batch['id']}/items", params={"status": "failed"}).json()
    assert items["total"] == 1 and items["items"][0]["error"]["category"] == "captions_unavailable"
    found = client.get(f"/api/batches/{batch['id']}/items", params={"search": "weekly"}).json()
    assert found["total"] == 1
    assert client.get(f"/api/batches/{batch['id']}/items", params={"search": "ÉLÉPHANT"}).json()["total"] == 1
    assert client.get(f"/api/batches/{batch['id']}/items", params={"search": "%"}).json()["total"] == 0

    archive = zipfile.ZipFile(io.BytesIO(client.get(f"/api/batches/{batch['id']}/export").content))
    assert sorted(archive.namelist()) == ["Weekly plan Éléphant.txt", "batch_report.json", "failed_urls.txt"]

    library = client.get("/api/transcripts", params={"search": "éléphant", "language": "en"}).json()
    assert library["total"] == 1 and library["languages"] == ["en"]
    transcript_id = library["transcripts"][0]["id"]
    download = client.get(f"/api/transcripts/{transcript_id}/download")
    assert download.text.startswith("Title: Weekly: plan? Éléphant")
    assert "Weekly%20plan%20%C3%89l%C3%A9phant.txt" in download.headers["content-disposition"]
    client.put("/api/settings", json={"include_headers": False, "include_timestamps": True})
    plain = client.get(f"/api/transcripts/{transcript_id}/download").text
    assert "Title:" not in plain and "Human verification: unchecked" in plain
    assert plain.split("\r\n\r\n", 1)[1].startswith("[00:00:00]")
    selected = client.post("/api/transcripts/export", json={"ids": [transcript_id]})
    assert zipfile.ZipFile(io.BytesIO(selected.content)).namelist() == ["Weekly plan Éléphant.txt"]
    assert client.delete(f"/api/transcripts/{transcript_id}").status_code == 200
    assert client.get("/api/transcripts").json()["total"] == 0


def test_failed_videos_can_be_retried_with_audio_from_the_summary(client):
    client.put("/api/settings", json={"request_interval_seconds": 0})
    text = f"https://youtu.be/{video_id(0)}\nhttps://youtu.be/{video_id(1)}\n" + "nope\n" * 250
    batch = finished(client, client.post("/api/batches", json={"text": text}).json()["id"])
    assert batch["invalid_count"] == 250 and len(batch["invalid"]) == 200
    assert batch["summary"]["audio_retryable"] == 1
    assert [(f["category"], f["count"]) for f in batch["summary"]["failures"]] == [("captions_unavailable", 1)]

    url = f"/api/batches/{batch['id']}/retry-failed-audio"
    assert client.post(url).status_code == 409
    assert client.post(url, json={"authorize_audio": False}).status_code == 409
    assert client.post(url, json={"authorize_audio": True}).status_code == 200
    again = finished(client, batch["id"])
    assert (again["stats"]["completed"], again["stats"]["failed"]) == (2, 0)
    assert again["summary"]["audio_retryable"] == 0


def test_validation(client):
    assert client.post("/api/batches", json={"text": "nothing here"}).status_code == 400
    assert client.post("/api/batches", json={"text": "PK\u0000\u0000"}).status_code == 400
    assert client.post("/api/batches", json={"text": LINKS, "options": {"force_audio": True}}).status_code == 400
    assert client.put("/api/settings", json={"caption_workers": 50}).status_code == 422
    assert client.post("/api/models/small/download", json={}).status_code == 400
    assert client.get("/api/batches/999").status_code == 404
    assert client.post("/api/items/999/skip").status_code == 404
    assert client.get("/api/nope").status_code == 404


def test_foreign_hosts_and_origins_are_refused(client):
    assert client.get("/api/health", headers={"host": "attacker.test"}).status_code == 403
    cross = client.post("/api/batches", json={"text": LINKS}, headers={"origin": "https://attacker.test"})
    assert cross.status_code == 403
    assert client.post("/api/parse", json={"text": LINKS}, headers={"origin": BASE}).status_code == 200
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/ws", headers={"origin": "https://attacker.test", "host": "127.0.0.1:8765"}):
            pass


def test_static_files_cannot_escape_the_build_folder(client):
    for path in ("/..%2Fsecret.txt", "/%2e%2e/secret.txt", "/assets/..%2F..%2Fsecret.txt"):
        assert "secret" not in client.get(path).text
    assert client.get("/batches/3").text == "<html>app</html>"
    assert "default-src 'self'" in client.get("/").headers["content-security-policy"]


def test_websocket_pushes_progress(client):
    with client.websocket_connect("/api/ws", headers={"host": "127.0.0.1:8765", "origin": BASE}) as socket:
        client.post("/api/batches", json={"text": LINKS})
        kinds = {message["type"] for message in socket.receive_json()["messages"]}
    assert "batch" in kinds
