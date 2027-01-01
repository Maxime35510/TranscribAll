"""Self-contained SQLite migration copies and fresh-directory recovery."""
from __future__ import annotations

import argparse
import os
import shutil
import sqlite3
from contextlib import closing
from itertools import zip_longest
from pathlib import Path
from uuid import uuid4

TABLES = ("batches", "items", "transcripts", "attempts", "settings", "sqlite_sequence")


def _scratch(target: Path) -> Path:
    """Limit name collisions and propagate a denied write immediately on Windows."""
    for _ in range(3):
        path = target.with_name(f"{target.name}.{uuid4().hex}.part")
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_RDWR, 0o600)
        except FileExistsError:
            continue
        os.close(fd)
        return path
    raise FileExistsError("Cannot allocate a unique recovery file")


def _refuse_sidecars(path: Path):
    if any(Path(str(path) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
        raise ValueError("Unexpected backup sidecar")


def _read(path: Path, *, standalone=False):
    uri = path.resolve().as_uri() + "?mode=ro"
    if standalone:
        _refuse_sidecars(path)
        if not path.is_file() or not path.stat().st_size or path.is_symlink():
            raise ValueError("Expected a nonempty, standalone backup file")
        uri += "&immutable=1"  # must work from this file alone, without a WAL
    return closing(sqlite3.connect(uri, uri=True))


def _check(conn: sqlite3.Connection, version: int) -> None:
    from .db import SCHEMA

    if version not in (1, 2) or conn.execute("PRAGMA user_version").fetchone()[0] != version:
        raise ValueError("Unexpected schema version")
    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)] or conn.execute(
            "PRAGMA foreign_key_check").fetchone():
        raise ValueError("Failed SQLite integrity or reference check")
    # Column order can differ between new and upgraded databases.
    omit = {"verified_at", "run_config", "paused_seconds", "queued_seconds", "retry_seconds",
            "cooldown_wait_seconds"}
    if version == 1:
        omit.update(("quality", "policy", "hidden", "evidence", "source", "rejected_id", "retry_options"))
    with closing(sqlite3.connect(":memory:")) as reference:
        reference.executescript(SCHEMA)
        for table in TABLES:
            sql = f"PRAGMA table_info({table})"
            expected = {r[1:] for r in reference.execute(sql) if r[1] not in omit}
            if {r[1:] for r in conn.execute(sql)} != expected:
                raise ValueError(f"Unexpected columns in {table}")


def _validate(path: Path, source: sqlite3.Connection, version: int) -> None:
    with _read(path, standalone=True) as copy:
        _check(copy, version)
        # Old databases have no UUID. Require the entire original schema and every row,
        # including sequence counters, from the writer-locked snapshot. Stream large rows.
        schema = "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
        for sql in [schema, *(f"SELECT rowid,* FROM {t} ORDER BY rowid" for t in TABLES)]:
            if any(a != b for a, b in zip_longest(source.execute(sql), copy.execute(sql))):
                raise ValueError("Backup contents differ from the database being upgraded")


def ensure_backup(database: Path, version: int) -> None:
    """Called inside BEGIN IMMEDIATE, before the first migration write."""
    backup = Path(f"{database}.v{version}.bak")
    try:
        _refuse_sidecars(backup)
        with _read(database) as source:
            if backup.exists():
                if backup.samefile(database):
                    raise ValueError("Backup points at the original database")
                _validate(backup, source, version)
                return
            scratch = _scratch(backup)
            try:
                with closing(sqlite3.connect(scratch)) as target:
                    source.backup(target)
                    target.execute("PRAGMA journal_mode=DELETE")
                _validate(scratch, source, version)
                os.replace(scratch, backup)
            finally:
                scratch.unlink(missing_ok=True)
    except (OSError, ValueError, sqlite3.Error) as exc:
        raise RuntimeError(f"Upgrade stopped. Cannot verify {backup.name}: {exc}. "
                           "Preserve the files and follow docs/RECOVERY.md before retrying.") from exc


def restore(backup: Path, destination: Path, version: int) -> Path:
    """Leave the original directory intact, including any uncheckpointed WAL."""
    destination.mkdir()  # refuse even an empty existing directory
    restored = destination / "transcriball.db"
    with _read(backup, standalone=True) as source:
        _check(source, version)
        scratch = _scratch(restored)
        try:
            shutil.copyfile(backup, scratch)
            _validate(scratch, source, version)
            os.replace(scratch, restored)
        finally:
            scratch.unlink(missing_ok=True)
    return restored


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("backup", type=Path)
    parser.add_argument("new_folder", type=Path)
    parser.add_argument("schema", type=int, choices=(1, 2))
    args = parser.parse_args()
    print("Verified and restored", restore(args.backup, args.new_folder, args.schema))
