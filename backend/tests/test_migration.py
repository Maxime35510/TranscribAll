"""Upgrading a database written by the audited version (schema 1). Only scratch copies are used."""
import sqlite3
from pathlib import Path

import pytest

from transcriball import db as db_module
from transcriball.db import Database
from transcriball.pipeline import Pipeline

V1 = (Path(__file__).parent / "schemas" / "v1.sql").read_text(encoding="utf-8")


def make_v1(path):
    conn = sqlite3.connect(path)
    conn.executescript(V1)
    conn.execute("PRAGMA user_version=1")
    conn.execute("INSERT INTO batches(name, options, created_at) VALUES ('Old', '{}', 1)")
    for ident, usable, warnings in ((1, 1, "[]"), (2, 0, '["Captions incomplete"]'), (3, 1, '["Sparse text"]')):
        conn.execute(
            "INSERT INTO transcripts(id, video_id, url, title, requested_language, method, text, segments,"
            " warnings, usable, created_at) VALUES (?,?,?,?,'auto','manual_captions','hello','[]',?,?,1)",
            (ident, f"vid{ident:08d}", "u", f"T{ident}", warnings, usable))
    conn.execute("INSERT INTO items(batch_id, position, video_id, url, status, transcript_id, updated_at)"
                 " VALUES (1, 0, 'vid00000001', 'u', 'completed', 1, 1)")
    conn.execute("INSERT INTO settings VALUES ('balanced_model', '\"medium\"')")
    conn.commit()
    conn.close()


def dump(path):
    conn = sqlite3.connect(path)
    try:
        version = conn.execute("PRAGMA user_version").fetchone()[0]
        schema = sorted(r[0] for r in conn.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL"))
        rows = {t: conn.execute(f"SELECT * FROM {t}").fetchall()
                for t in ("batches", "items", "transcripts", "settings")}
        return version, schema, rows
    finally:
        conn.close()


def test_old_data_survives_and_is_marked_as_unchecked(tmp_path):
    path = tmp_path / "old.db"
    make_v1(path)
    before = dump(path)
    db = Database(path)
    try:
        rows = db.all("SELECT id, text, warnings, usable, quality, policy, hidden FROM transcripts ORDER BY id")
        assert [(r["quality"], r["policy"], r["hidden"]) for r in rows] == [
            ("needs_review", 1, 0), ("rejected", 1, 0), ("needs_review", 1, 0)]
        assert [(r["text"], r["usable"]) for r in rows] == [("hello", 1), ("hello", 0), ("hello", 1)]
        item = db.one("SELECT * FROM items")
        assert (item["status"], item["transcript_id"], item["rejected_id"]) == ("completed", 1, None)
        assert db.load_settings().balanced_model == "medium"
        assert db.one("PRAGMA user_version")["user_version"] == 3  # schema 3 since Phase 4B
    finally:
        db.close()
    assert dump(tmp_path / "old.db.v1.bak") == before, "the backup must be the untouched original"
    Database(path).close()  # opening again changes nothing and does not fail


def test_a_failed_migration_leaves_the_old_database_untouched(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    make_v1(path)
    before = dump(path)
    monkeypatch.setattr(db_module, "MIGRATION_V2", (*db_module.MIGRATION_V2, "ALTER TABLE nothing ADD COLUMN x"))
    with pytest.raises(sqlite3.OperationalError):
        Database(path)
    assert dump(path) == before


def test_a_new_database_starts_at_the_current_schema(tmp_path):
    db = Database(tmp_path / "new.db")
    try:
        assert db.one("PRAGMA user_version")["user_version"] == 3  # schema 3 since Phase 4B
    finally:
        db.close()
    assert not (tmp_path / "new.db.v1.bak").exists()


def test_review_counts_never_read_the_transcript_rows(tmp_path):
    """`quality` is stored after the transcript text, so reading it from the table walks every overflow page."""
    make_v1(tmp_path / "t.db")
    database = Database(tmp_path / "t.db")  # the index must also exist after an upgrade
    statements: list[str] = []
    database.conn.set_trace_callback(statements.append)
    Pipeline(database, None, None, tmp_path).batch_stats(1)
    database.conn.set_trace_callback(None)
    query = next(s for s in statements if "quality" in s)
    plan = " ".join(row["detail"] for row in database.all(f"EXPLAIN QUERY PLAN {query}"))
    assert "COVERING INDEX idx_transcripts_review" in plan, plan
    database.close()


def columns(path):
    conn = sqlite3.connect(path)
    try:
        return {table: sorted((c[1], c[2], c[3], c[4]) for c in conn.execute(f"PRAGMA table_info({table})"))
                for table in ("batches", "items", "transcripts", "settings", "attempts")}
    finally:
        conn.close()


@pytest.mark.parametrize("version", [1, 2])
def test_an_upgraded_database_has_the_same_columns_as_a_new_one(tmp_path, version):
    old = tmp_path / "old.db"
    if version == 1:
        make_v1(old)
    else:
        conn = sqlite3.connect(old)
        conn.executescript((Path(__file__).parent / "schemas" / "v2.sql").read_text(encoding="utf-8"))
        conn.execute("PRAGMA user_version=2")
        conn.commit()
        conn.close()
    Database(old).close()
    Database(tmp_path / "new.db").close()
    assert columns(old) == columns(tmp_path / "new.db")
