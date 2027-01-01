"""Q1/Q4: a second attempt can be compared with the first, and a person's check is kept apart."""
from fastapi.testclient import TestClient

from fakes import FakeEngine, FakeProvider, video_id
from test_api import BASE, finished
from transcriball.main import create_app


def start(tmp_path):
    provider, engine = FakeProvider(), FakeEngine()
    provider.add(video_id(0), manual=False)
    app = create_app(database=tmp_path / "api.db", provider=provider, engine=engine, dist=tmp_path,
                     idle_seconds=0.005, min_interval=0)
    return TestClient(app, base_url=BASE), engine


def transcribed(client):
    client.put("/api/settings", json={"request_interval_seconds": 0})
    batch = client.post("/api/batches", json={"text": f"https://youtu.be/{video_id(0)}",
                                               "options": {"audio_authorized": True}}).json()
    finished(client, batch["id"])
    return client.get(f"/api/batches/{batch['id']}/items").json()["items"][0]


def test_versions_are_kept_compared_and_chosen_by_the_user(tmp_path):
    client, engine = start(tmp_path)
    with client:
        item = transcribed(client)
        engine.text = "completely different words in the second attempt"
        client.post(f"/api/items/{item['id']}/retry-audio", json={"profile": "fast", "vad": False})
        finished(client, item["batch_id"])
        second = client.get(f"/api/items/{item['id']}").json()
        assert second["transcript_id"] != item["transcript_id"] or second["outcome"] == "rejected"

        versions = client.get(f"/api/transcripts/{item['transcript_id']}/versions").json()["versions"]
        assert len(versions) == 2
        newest, oldest = versions
        assert oldest["id"] == item["transcript_id"] and oldest["settings"]["vad"] is True
        assert (newest["settings"]["vad"], newest["settings"]["beam"]) == (False, 1)
        assert "text" not in newest and newest["words"] > 0

        diff = client.get(f"/api/transcripts/{oldest['id']}/compare/{newest['id']}").json()
        assert diff["words"] == [oldest["words"], newest["words"]]
        assert {c["op"] for c in diff["changes"]} - {"equal"}
        assert " ".join(c["a"] for c in diff["changes"] if c["a"]) == client.get(
            f"/api/transcripts/{oldest['id']}").json()["text"].replace("\n", " ").strip()

        assert client.post(f"/api/items/{item['id']}/use", json={"transcript_id": oldest["id"]}).status_code == 200
        chosen = client.get(f"/api/items/{item['id']}").json()
        assert (chosen["transcript_id"], chosen["status"], chosen["error"]) == (oldest["id"], "completed", None)


def test_a_version_of_another_video_or_a_rejected_one_cannot_be_chosen(tmp_path):
    client, engine = start(tmp_path)
    with client:
        item = transcribed(client)
        engine.text = "loop"  # rejected as a repetition loop
        client.post(f"/api/items/{item['id']}/retry-audio", json={})
        finished(client, item["batch_id"])
        rejected = client.get(f"/api/items/{item['id']}").json()["rejected_id"]
        assert rejected
        for transcript in (rejected, 999):
            response = client.post(f"/api/items/{item['id']}/use", json={"transcript_id": transcript})
            assert response.status_code in (404, 409)
        assert client.get(f"/api/transcripts/{item['transcript_id']}/compare/999").status_code == 404


def test_a_human_check_is_recorded_apart_from_the_automatic_result(tmp_path):
    client, _ = start(tmp_path)
    with client:
        item = transcribed(client)
        tid = item["transcript_id"]
        assert client.get(f"/api/transcripts/{tid}").json()["verified_at"] is None
        assert client.put(f"/api/transcripts/{tid}/verified", json={"verified": True}).status_code == 200
        checked = client.get(f"/api/transcripts/{tid}").json()
        assert checked["verified_at"] and checked["quality"] == "completed"
        assert client.get("/api/transcripts").json()["transcripts"][0]["verified_at"]
        assert "Checked by a person:" in client.get(f"/api/transcripts/{tid}/download?headers=true").text
        client.put(f"/api/transcripts/{tid}/verified", json={"verified": False})
        assert "Checked by a person:" not in client.get(f"/api/transcripts/{tid}/download?headers=true").text
