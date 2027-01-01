"""R3. Only synthetic source schemas and throwaway recovery directories."""
import shutil
import sqlite3
from contextlib import closing

import pytest

from test_migration import dump, make_v1
from transcriball import db, recovery


@pytest.fixture(params=[1, 2])
def legacy(tmp_path, request):
    version = request.param
    source = tmp_path / "transcriball.db"
    make_v1(source)
    with closing(sqlite3.connect(source)) as conn:
        if version == 2:
            for statement in db.MIGRATION_V2:
                conn.execute(statement)
            conn.execute("PRAGMA user_version=2")
        conn.execute("UPDATE transcripts SET text='Mémoire 日本語' WHERE id=1")
        conn.commit()
    return source, tmp_path / f"transcriball.db.v{version}.bak", version


@pytest.mark.parametrize("damage", ["zero", "truncated", "garbage", "wrong schema", "other data",
                                    "wrong columns", "unreadable", "sidecar", "hardlink"])
def test_invalid_recovery_path_stops_migration(legacy, damage, monkeypatch):
    source, backup, version = legacy
    before = dump(source)
    if damage == "hardlink":
        backup.hardlink_to(source)
    else:
        shutil.copyfile(source, backup)
    if damage in ("zero", "truncated", "garbage"):
        backup.write_bytes({"zero": b"", "truncated": backup.read_bytes()[:512], "garbage": b"not sqlite"}[damage])
    elif damage == "unreadable":
        original = recovery._read

        def denied(path, **kwargs):
            if path == backup:
                raise PermissionError("locked")
            return original(path, **kwargs)
        monkeypatch.setattr(recovery, "_read", denied)
    elif damage == "sidecar":
        backup.with_name(backup.name + "-wal").write_bytes(b"old")
    elif damage != "hardlink":
        with closing(sqlite3.connect(backup)) as conn:
            conn.execute({"wrong schema": f"PRAGMA user_version={3-version}",
                          "other data": "UPDATE transcripts SET text='Different' WHERE id=1",
                          "wrong columns": "ALTER TABLE items DROP COLUMN note"}[damage])
            conn.commit()
    with pytest.raises(RuntimeError, match="Upgrade stopped"):
        db.Database(source)
    assert dump(source) == before


def test_atomic_publication_failure_and_retry(legacy, monkeypatch):
    source, backup, version = legacy
    before = dump(source)

    def interrupt(temp, final):
        assert dump(temp) == before and not final.exists()
        raise OSError("simulated interruption")

    with monkeypatch.context() as patch:
        patch.setattr(recovery.os, "replace", interrupt)
        with pytest.raises(RuntimeError, match="interruption"):
            db.Database(source)
    assert not list(source.parent.glob(backup.name + "*")) and dump(source) == before
    with monkeypatch.context() as patch:
        patch.setattr(db, "MIGRATION_V3", (*db.MIGRATION_V3, "INVALID SQL"))
        with pytest.raises(sqlite3.OperationalError):
            db.Database(source)
    assert dump(backup) == before
    db.Database(source).close()  # the prior valid copy can be used again
    assert dump(backup) == before


def test_restore_from_live_wal_snapshot_in_fresh_directory(legacy, tmp_path):
    source, backup, version = legacy
    with closing(sqlite3.connect(source)) as holder:
        holder.execute("PRAGMA journal_mode=WAL")
        holder.execute("UPDATE transcripts SET warnings=? WHERE id=3", ('["quoted"]',))
        holder.commit()
        before = dump(source)
        db.Database(source).close()
    assert dump(backup) == before
    for ext in ("-wal", "-shm"):
        (tmp_path / (source.name + ext)).write_bytes(b"stale")
    with pytest.raises(FileExistsError):
        recovery.restore(backup, tmp_path, version)
    restored = recovery.restore(backup, tmp_path / "clean", version)
    assert list(restored.parent.iterdir()) == [restored]
    assert dump(restored) == before
    for ext in ("-wal", "-shm"):
        assert (tmp_path / (source.name + ext)).read_bytes() == b"stale"
    upgraded = db.Database(restored)
    try:
        assert upgraded.transcript(1)["text"] == "Mémoire 日本語"
        assert upgraded.transcript(3)["warnings"][-1] == "quoted"
        assert upgraded.one("SELECT transcript_id FROM items")["transcript_id"] == 1
        assert upgraded.one("PRAGMA integrity_check")["integrity_check"] == "ok"
    finally:
        upgraded.close()


def test_restore_refuses_a_backup_with_unmerged_sidecars(legacy, tmp_path):
    source, backup, version = legacy
    db.Database(source).close()
    backup.with_name(backup.name + "-wal").write_bytes(b"unknown")
    destination = tmp_path / "restored"
    with pytest.raises(ValueError, match="sidecar"):
        recovery.restore(backup, destination, version)
    assert not (destination / "transcriball.db").exists()


@pytest.mark.parametrize("error,limit", [(PermissionError, 1), (FileExistsError, 3)])
def test_bounded_recovery_creation(legacy, monkeypatch, error, limit):
    source, backup, version = legacy
    original = dump(source)
    calls = []

    def refuse(path, flags, mode):
        calls.append(path)
        assert flags & recovery.os.O_EXCL
        assert len(calls) <= limit
        raise error("blocked")

    with monkeypatch.context() as patch:
        patch.setattr(recovery.os, "open", refuse)
        with pytest.raises(RuntimeError, match="Upgrade stopped"):
            db.Database(source)
        assert len(calls) == limit
        calls.clear()
        with pytest.raises(error):
            recovery.restore(source, source.parent / "restore", version)
        assert len(calls) == limit
    assert dump(source) == original and not backup.exists()
    assert not list(source.parent.rglob("*.part"))
