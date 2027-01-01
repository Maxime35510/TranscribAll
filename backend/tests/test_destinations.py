import errno
import json
import os
import subprocess
import threading
import time
import uuid
import zipfile
from types import SimpleNamespace

import pytest

from fastapi import HTTPException
from fastapi.testclient import TestClient

from fakes import FakeEngine, FakeProvider
from test_api import BASE, LINKS, client, finished
from transcriball.db import Database
from transcriball.main import create_app
from transcriball import destinations


def result(client, batch_id):
    for _ in range(200):
        batch = client.get(f"/api/batches/{batch_id}").json()
        saved = batch["options"].get("export_result")
        if batch["status"] == "completed" and saved and ("path" in saved or "error" in saved):
            return saved
        time.sleep(.025)
    pytest.fail("no automatic export result")


def test_automatic_and_manual_zip(client, tmp_path):
    defaults = dict(default_export_folder=str(tmp_path), auto_export=True, request_interval_seconds=0)
    assert client.put("/api/settings", json=defaults).is_success
    assert client.app.state.pipeline.db.load_settings().default_export_folder == str(tmp_path)
    folder = tmp_path / "Other"
    folder.mkdir()
    existing = folder / "Class.zip"
    existing.write_bytes(b"keep")
    body = dict(name="Class", text=LINKS, export_folder=str(folder))
    batch = client.post("/api/batches", json=body).json()["id"]
    saved = result(client, batch)
    assert saved["path"] == str(folder / "Class (2).zip")
    assert existing.read_bytes() == b"keep"
    with zipfile.ZipFile(saved["path"]) as archive:
        assert archive.testzip() is None
        report = json.loads(archive.read("batch_report.json"))
        assert "export_folder" not in report["batch"]["options"]
        assert "Weekly plan Éléphant.txt" in archive.namelist()
    url = f"/api/batches/{batch}/export/save"
    manual = client.post(url, json=dict(folder=str(folder), name="../Class")).json()
    assert manual["path"] == str(folder / "Class (3).zip")
    assert not list(tmp_path.glob("*.zip"))
    assert not list(folder.glob("*.part"))
    assert client.post(f"/api/batches/{batch}/retry-failed").is_success
    assert result(client, batch)["path"] == str(folder / "Class (4).zip")


def test_default_folder_and_opt_out(client, tmp_path):
    settings = dict(default_export_folder=str(tmp_path), auto_export=True, request_interval_seconds=0)
    client.put("/api/settings", json=settings)
    batch = client.post("/api/batches", json=dict(name="Notes", text=LINKS)).json()["id"]
    assert result(client, batch)["path"] == str(tmp_path / "Notes.zip")
    other = client.post("/api/batches", json=dict(name="Skip", text=LINKS, auto_export=False)).json()["id"]
    assert not finished(client, other)["options"]["auto_export"]
    assert not (tmp_path / "Skip.zip").exists()


def test_invalid_destinations(client, tmp_path, monkeypatch):
    for value in ("", "relative", str(tmp_path / ".."), str(tmp_path / "missing"),
                  str(tmp_path / "secret.txt"), str(tmp_path / "data"), r"\\server\share", r"\\?\C:\temp"):
        assert client.put("/api/settings", json=dict(default_export_folder=value, auto_export=True)).status_code == 400
        assert client.post("/api/batches", json=dict(text=LINKS, export_folder=value, auto_export=True)).status_code == 400

    monkeypatch.setattr(destinations.shutil, "disk_usage", lambda folder: type("Usage", (), {"free": 0}))
    response = client.put("/api/settings", json=dict(default_export_folder=str(tmp_path)))
    assert response.status_code == 400 and "space" in response.json()["detail"]


def test_auto_failure_keeps_browser_export(client, tmp_path, monkeypatch):
    def fail(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(destinations, "build_zip", fail)
    client.put("/api/settings", json={"request_interval_seconds": 0})
    batch = client.post("/api/batches", json=dict(text=LINKS, auto_export=True, export_folder=str(tmp_path))).json()["id"]
    assert "permissions" in result(client, batch)["error"]
    assert not list(tmp_path.glob("*.part"))
    assert client.get(f"/api/batches/{batch}/export").content.startswith(b"PK")


def test_restart_recovers_pending_without_repeating_interrupted_save(tmp_path):
    path = tmp_path / "restart.db"
    db = Database(path)
    options = dict(auto_export=True, export_folder=str(tmp_path))
    pending = db.create_batch("Pending", options, [], [])
    interrupted = db.create_batch("Interrupted", dict(options, export_result={"saving": True}), [], [])
    db.execute("UPDATE batches SET status='completed', finished_at=123")
    db.close()
    for _ in range(2):
        app = create_app(database=path, provider=FakeProvider(), engine=FakeEngine(), run_pipeline=False)
        with TestClient(app, base_url=BASE) as browser:
            assert result(browser, pending)["path"] == str(tmp_path / "Pending.zip")
            assert "interrupted" in result(browser, interrupted)["error"]
    assert list(tmp_path.glob("*.zip")) == [tmp_path / "Pending.zip"]


def test_native_actions_require_local_request_and_directory(client, tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr(destinations.os, "startfile", lambda *args: opened.append(args), raising=False)
    monkeypatch.setattr(destinations, "pick_folder", lambda: {"folder": str(tmp_path)})
    for route in ("pick", "open"):
        assert client.post("/api/exports/" + route, json={"folder": str(tmp_path)},
                           headers={"Origin": "https://example.com"}).status_code == 403
    assert client.post("/api/exports/pick").json()["folder"] == str(tmp_path)
    assert client.post("/api/exports/open", json={"folder": str(tmp_path / "secret.txt")}).status_code == 400
    assert client.post("/api/exports/open", json={"folder": str(tmp_path)}).is_success
    assert opened == [(str(tmp_path), "explore")]


def usage(free):
    return lambda folder: SimpleNamespace(free=free)


def promptly(call, seconds=10):
    """The result of call(), failing instead of hanging if it never returns."""
    outcome = []

    def run():
        try:
            outcome.append((True, call()))
        except BaseException as exc:
            outcome.append((False, exc))

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    thread.join(seconds)
    assert outcome, "no answer: file creation is still retrying"
    ok, value = outcome[0]
    if not ok:
        raise value
    return value


@pytest.fixture
def locked(tmp_path):
    """A scratch folder in which Windows really refuses new files. Only its own permissions change."""
    if os.name != "nt":
        pytest.skip("Windows file permissions")
    folder = tmp_path / "Locked"
    folder.mkdir()
    (folder / "Notes.zip").write_bytes(b"keep")
    everyone = "*S-1-1-0"
    subprocess.run(["icacls.exe", str(folder), "/deny", f"{everyone}:(WD,AD)"], check=True, capture_output=True)
    try:
        yield folder
    finally:
        subprocess.run(["icacls.exe", str(folder), "/remove:d", everyone], check=True, capture_output=True)


def test_denied_folder_is_refused_and_other_exports_continue(client, tmp_path, locked):
    client.put("/api/settings", json={"request_interval_seconds": 0})
    good = tmp_path / "Good"
    good.mkdir()
    response = promptly(lambda: client.put("/api/settings", json=dict(default_export_folder=str(locked))))
    assert response.status_code == 400 and "write" in response.json()["detail"]
    response = promptly(lambda: client.post("/api/batches", json=dict(
        name="Notes", text=LINKS, export_folder=str(locked), auto_export=True)))
    assert response.status_code == 400 and "automatic ZIP saving" in response.json()["detail"]
    created = promptly(lambda: client.post("/api/batches", json=dict(
        name="Notes", text=LINKS, export_folder=str(locked), auto_export=False))).json()
    assert created["warning"]
    batch = created["id"]
    finished(client, batch)
    url = f"/api/batches/{batch}/export/save"
    assert promptly(lambda: client.post(url, json=dict(folder=str(locked)))).status_code == 400
    assert promptly(lambda: client.post(url, json=dict(folder=str(good)))).is_success
    assert promptly(lambda: client.get(f"/api/batches/{batch}/export")).content.startswith(b"PK")
    assert client.get("/api/health").is_success
    assert os.listdir(locked) == ["Notes.zip"] and (locked / "Notes.zip").read_bytes() == b"keep"


def test_writing_a_zip_into_a_denied_folder_fails_promptly(locked, monkeypatch):
    # Permission lost between the check and the write: the write itself must give up too.
    monkeypatch.setattr(destinations, "validate_folder", destinations.folder_path)
    with pytest.raises(HTTPException) as caught:
        promptly(lambda: destinations.save_zip(str(locked), "Notes", []))
    assert caught.value.status_code == 400 and "permissions" in caught.value.detail
    assert os.listdir(locked) == ["Notes.zip"] and (locked / "Notes.zip").read_bytes() == b"keep"


def test_refused_creation_is_not_retried(tmp_path, monkeypatch):
    calls = []

    def denied(path, *args, **kwargs):
        calls.append(path)
        if len(calls) > 20:
            pytest.fail("creation is being retried")
        raise PermissionError(errno.EACCES, "denied")

    monkeypatch.setattr(destinations.os, "open", denied)
    with pytest.raises(HTTPException):
        destinations.validate_folder(str(tmp_path))
    assert len(calls) == 1


def test_a_taken_name_is_never_overwritten_and_gives_up(tmp_path, monkeypatch):
    fixed = uuid.UUID(int=1)
    monkeypatch.setattr(destinations.uuid, "uuid4", lambda: fixed)
    taken = tmp_path / f"transcriball-{fixed.hex}.part"
    taken.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        destinations.create_file(tmp_path, ".part")
    assert taken.read_bytes() == b"keep"


def test_unfinished_zip_is_named_as_ours_and_removed(tmp_path, monkeypatch):
    out = tmp_path / "Out"
    out.mkdir()
    seen = []

    def full(target, rows, **kwargs):
        seen.extend(os.listdir(out))
        target.write(b"partial")
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(destinations, "build_zip", full)
    with pytest.raises(HTTPException) as caught:
        destinations.save_zip(str(out), "Notes", [])
    assert "space" in caught.value.detail
    assert len(seen) == 1 and seen[0].startswith("transcriball-") and seen[0].endswith(".part")
    assert not os.listdir(out)

    def locked_file(*args, **kwargs):
        raise PermissionError

    monkeypatch.setattr(destinations.Path, "unlink", locked_file)
    with pytest.raises(HTTPException) as caught:
        destinations.save_zip(str(out), "Notes", [])
    assert "space" in caught.value.detail  # the first error, not the failed cleanup


def test_missing_default_folder_blocks_nothing_else(client, tmp_path):
    drive = tmp_path / "Drive"
    drive.mkdir()
    saved = dict(default_export_folder=str(drive), auto_export=True, request_interval_seconds=0)
    assert client.put("/api/settings", json=saved).is_success
    drive.rmdir()
    assert client.put("/api/settings", json=dict(saved, theme="dark")).is_success
    assert client.post("/api/batches", json=dict(text=LINKS)).status_code == 400  # it would save automatically
    created = client.post("/api/batches", json=dict(text=LINKS, auto_export=False))
    assert created.is_success and "export folder" in created.json()["warning"]
    # Changing the export choice is still checked.
    assert client.put("/api/settings", json=dict(saved, default_export_folder=str(drive / "x"))).status_code == 400
    assert client.put("/api/settings", json=dict(saved, auto_export=False)).is_success
    assert client.put("/api/settings", json=saved).status_code == 400
    assert client.put("/api/settings", json=dict(default_export_folder="", request_interval_seconds=0)).is_success


def test_zip_needs_only_room_for_itself(client, tmp_path, monkeypatch):
    client.put("/api/settings", json={"request_interval_seconds": 0, "min_free_disk_mb": 1000000})
    monkeypatch.setattr(destinations.shutil, "disk_usage", usage(900 * 1024 ** 2))
    assert destinations.save_zip(str(tmp_path), "Room", [])["path"] == str(tmp_path / "Room.zip")
    monkeypatch.setattr(destinations.shutil, "disk_usage", usage(1024 ** 2))
    with pytest.raises(HTTPException) as caught:
        destinations.save_zip(str(tmp_path), "Room", [])
    assert "space" in caught.value.detail


def test_pasted_quoted_path_is_accepted(client, tmp_path):
    folder = tmp_path / "My ZIPs"
    folder.mkdir()
    for pasted in (f'"{folder}"', f'  {folder}  ', f' "{folder}" '):
        response = client.put("/api/settings", json=dict(default_export_folder=pasted, auto_export=True))
        assert response.json()["default_export_folder"] == str(folder)
    for pasted in (f'"{folder}', '""', '"relative"', f'"{tmp_path / "data"}"'):
        body = dict(default_export_folder=pasted, auto_export=True)
        assert client.put("/api/settings", json=body).status_code == 400


def test_saving_by_hand_replaces_a_failed_automatic_result(client, tmp_path, monkeypatch):
    client.put("/api/settings", json={"request_interval_seconds": 0})
    with monkeypatch.context() as patch:
        def fail(*args, **kwargs):
            raise PermissionError

        patch.setattr(destinations, "build_zip", fail)
        batch = client.post("/api/batches", json=dict(
            name="Notes", text=LINKS, auto_export=True, export_folder=str(tmp_path))).json()["id"]
        assert result(client, batch)["error"]
    url = f"/api/batches/{batch}/export/save"
    path = client.post(url, json=dict(folder=str(tmp_path))).json()["path"]
    saved = client.get(f"/api/batches/{batch}").json()["options"]["export_result"]
    assert saved["path"] == path and saved["manual"] and "error" not in saved
    client.post(url, json=dict(folder=str(tmp_path)))  # a later copy does not replace the recorded save
    assert client.get(f"/api/batches/{batch}").json()["options"]["export_result"]["path"] == path
