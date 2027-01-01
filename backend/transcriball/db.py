"""SQLite persistence. One connection guarded by a lock; writes are wrapped in transactions."""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
import zlib
from contextlib import contextmanager
from pathlib import Path

from .captions import Segment, base_language
from .config import Settings
from .recovery import ensure_backup

log = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS batches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    pause_reason TEXT,
    options TEXT NOT NULL,
    invalid TEXT NOT NULL DEFAULT '[]',
    duplicates INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    finished_at REAL,
    active_seconds REAL NOT NULL DEFAULT 0,
    paused_seconds REAL NOT NULL DEFAULT 0,
    queued_seconds REAL NOT NULL DEFAULT 0,   -- running, but waiting behind another batch
    retry_seconds REAL NOT NULL DEFAULT 0,
    cooldown_wait_seconds REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS transcripts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    video_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT,
    duration REAL,
    language TEXT,
    requested_language TEXT NOT NULL,
    method TEXT NOT NULL,
    model TEXT,
    settings_key TEXT NOT NULL DEFAULT '',
    text TEXT NOT NULL,
    segments TEXT NOT NULL,
    warnings TEXT NOT NULL DEFAULT '[]',
    usable INTEGER NOT NULL DEFAULT 1,
    created_at REAL NOT NULL,
    quality TEXT NOT NULL DEFAULT 'needs_review',  -- completed | needs_review | rejected
    policy INTEGER NOT NULL DEFAULT 1,             -- version of the checks and cleanup that produced it
    hidden INTEGER NOT NULL DEFAULT 0,             -- removed from the library, still used by a batch
    evidence TEXT NOT NULL DEFAULT '{}',
    source BLOB,                                   -- compressed captions or recognition output before cleanup
    verified_at REAL                               -- when the user said they had checked it
);
CREATE INDEX IF NOT EXISTS idx_transcripts_video ON transcripts(video_id);
-- `quality` follows the transcript text in each row, so counting it from the table reads every page of that text.
CREATE INDEX IF NOT EXISTS idx_transcripts_review ON transcripts(id, quality);
CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    batch_id INTEGER NOT NULL REFERENCES batches(id) ON DELETE CASCADE,
    position INTEGER NOT NULL,
    video_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT,
    duration REAL,
    language TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    method TEXT,
    progress REAL,
    attempts INTEGER NOT NULL DEFAULT 0,
    auto_retries INTEGER NOT NULL DEFAULT 0,
    interrupts INTEGER NOT NULL DEFAULT 0,
    run_id INTEGER NOT NULL DEFAULT 0,
    priority INTEGER NOT NULL DEFAULT 0,
    next_retry_at REAL,
    requested_language TEXT,
    force_audio INTEGER NOT NULL DEFAULT 0,
    audio_authorized INTEGER NOT NULL DEFAULT 0,
    force_fresh INTEGER NOT NULL DEFAULT 0,
    cached INTEGER NOT NULL DEFAULT 0,
    transcript_id INTEGER REFERENCES transcripts(id) ON DELETE SET NULL,
    note TEXT,
    error_category TEXT,
    error_detail TEXT,
    processing_seconds REAL NOT NULL DEFAULT 0,
    updated_at REAL NOT NULL,
    rejected_id INTEGER REFERENCES transcripts(id) ON DELETE SET NULL,  -- latest attempt that was rejected
    retry_options TEXT,
    run_config TEXT,  -- the processing configuration frozen when the current run started
    UNIQUE(batch_id, video_id)
);
CREATE INDEX IF NOT EXISTS idx_items_claim ON items(status, priority DESC, batch_id, position);
CREATE INDEX IF NOT EXISTS idx_items_batch ON items(batch_id, position);
CREATE INDEX IF NOT EXISTS idx_items_video ON items(video_id, status);
CREATE TABLE IF NOT EXISTS attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    attempt INTEGER NOT NULL,
    stage TEXT NOT NULL,
    category TEXT NOT NULL,
    detail TEXT,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_attempts_item ON attempts(item_id);
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
"""

SCHEMA_VERSION = 3
POLICY = 4  # quality checks and transcript cleanup; older transcripts are kept but not reused
MIGRATION_V2 = (
    "ALTER TABLE transcripts ADD COLUMN quality TEXT NOT NULL DEFAULT 'needs_review'",
    "ALTER TABLE transcripts ADD COLUMN policy INTEGER NOT NULL DEFAULT 1",
    "ALTER TABLE transcripts ADD COLUMN hidden INTEGER NOT NULL DEFAULT 0",
    "ALTER TABLE transcripts ADD COLUMN evidence TEXT NOT NULL DEFAULT '{}'",
    "UPDATE transcripts SET quality='rejected' WHERE usable=0",
    "ALTER TABLE items ADD COLUMN rejected_id INTEGER REFERENCES transcripts(id) ON DELETE SET NULL",
    "ALTER TABLE items ADD COLUMN retry_options TEXT",
    "ALTER TABLE transcripts ADD COLUMN source BLOB",
)
MIGRATION_V3 = (
    "ALTER TABLE transcripts ADD COLUMN verified_at REAL",
    "ALTER TABLE items ADD COLUMN run_config TEXT",
    *(f"ALTER TABLE batches ADD COLUMN {name} REAL NOT NULL DEFAULT 0"
      for name in ("paused_seconds", "queued_seconds", "retry_seconds", "cooldown_wait_seconds")),
)

ACTIVE = ("metadata", "captions", "downloading", "transcribing")
QUEUED = ("pending", "caption_queued", "audio_queued", "transcribe_queued")
TERMINAL = ("completed", "failed", "skipped", "cancelled")


def marks(values) -> str:
    return ",".join("?" * len(values))


class Snapshot:
    """Read-only view of the database as it was at the first query."""

    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def all(self, sql: str, params=()) -> list[dict]:
        return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params=()) -> dict | None:
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row else None


class Database:
    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self.path = str(path)
        self._readers: list[sqlite3.Connection] = []  # idle read connections; opening one per read is slow
        self._closed = False
        self.conn = self._connect()
        try:
            self._migrate()
            self.conn.executescript(SCHEMA)
            self.conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")
        except BaseException:
            self.conn.close()
            raise

    def _migrate(self) -> None:
        """Upgrade an existing database in one transaction, after keeping a copy of it."""
        transcripts = {row[1] for row in self.conn.execute("PRAGMA table_info(transcripts)")}
        items = {row[1] for row in self.conn.execute("PRAGMA table_info(items)")}
        if not transcripts:
            return  # a new database
        if "quality" not in transcripts:
            version, statements = 1, (*MIGRATION_V2, *MIGRATION_V3)
        elif "run_config" not in items:
            version, statements = 2, MIGRATION_V3
        else:
            return  # up to date
        with self.transaction() as conn:
            ensure_backup(Path(self.path), version)
            for statement in statements:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version={SCHEMA_VERSION}")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None, timeout=30)
        conn.row_factory = sqlite3.Row
        # SQLite's LIKE only ignores case for ASCII; searches compare casefolded text instead.
        conn.create_function("fold", 1, lambda value: (value or "").casefold(), deterministic=True)
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA synchronous=NORMAL")
        conn.execute("PRAGMA foreign_keys=ON")
        return conn

    def close(self) -> None:
        with self._lock:
            self._closed = True
            while self._readers:
                self._readers.pop().close()
            self.conn.close()

    @contextmanager
    def transaction(self):
        with self._lock:
            if self.conn.in_transaction:
                yield self.conn
                return
            self.conn.execute("BEGIN IMMEDIATE")
            try:
                yield self.conn
                self.conn.execute("COMMIT")  # can fail too, and then leaves the transaction open
            except BaseException:
                self._abandon()
                raise

    def _abandon(self) -> None:
        """Roll back, or replace the connection if even that fails."""
        try:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
        except sqlite3.Error:
            log.exception("Rollback failed; reopening the database")
            self.conn.close()
            self.conn = self._connect()

    def execute(self, sql: str, params=()) -> sqlite3.Cursor:
        with self._lock:
            return self.conn.execute(sql, params)

    def all(self, sql: str, params=()) -> list[dict]:
        with self._lock:
            return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params=()) -> dict | None:
        with self._lock:
            row = self.conn.execute(sql, params).fetchone()
            return dict(row) if row else None

    @contextmanager
    def snapshot(self):
        """A consistent view on a read connection. With WAL it neither blocks writers nor waits for them."""
        try:
            conn = self._readers.pop()
        except IndexError:
            conn = self._connect()
        try:
            conn.execute("BEGIN")
            yield Snapshot(conn)
        finally:
            self._release(conn)

    def _release(self, conn: sqlite3.Connection) -> None:
        try:
            if conn.in_transaction:
                conn.execute("ROLLBACK")
            if not self._closed:
                self._readers.append(conn)
                return
        except sqlite3.Error:
            log.warning("Discarding a read connection", exc_info=True)
        conn.close()

    # Settings -----------------------------------------------------------------------------------
    def load_settings(self) -> Settings:
        stored = {r["key"]: json.loads(r["value"]) for r in self.all("SELECT key, value FROM settings")}
        try:
            return Settings(**stored)
        except ValueError:
            return Settings()

    def save_settings(self, settings: Settings) -> None:
        with self.transaction() as conn:
            conn.executemany("INSERT OR REPLACE INTO settings(key, value) VALUES (?, ?)",
                             [(k, json.dumps(v)) for k, v in settings.model_dump().items()])

    # Batches ------------------------------------------------------------------------------------
    def create_batch(self, name: str, options: dict, videos: list[dict], invalid: list[dict],
                     duplicates: int = 0) -> int:
        now = time.time()
        with self.transaction() as conn:
            batch_id = conn.execute(
                "INSERT INTO batches(name, options, invalid, duplicates, created_at) VALUES (?,?,?,?,?)",
                (name, json.dumps(options), json.dumps(invalid), duplicates, now)).lastrowid
            conn.executemany(
                "INSERT OR IGNORE INTO items(batch_id, position, video_id, url, force_audio, audio_authorized,"
                " force_fresh, updated_at) VALUES (?,?,?,?,?,?,?,?)",
                [(batch_id, index, v["video_id"], v["url"], int(options.get("force_audio", False)),
                  int(options.get("audio_authorized", False)), int(options.get("force_fresh", False)), now)
                 for index, v in enumerate(videos)])
        return batch_id

    # Transcripts --------------------------------------------------------------------------------
    def save_transcript(self, *, video_id: str, url: str, title: str | None, duration: float | None,
                        language: str | None, requested_language: str, method: str, model: str | None,
                        settings_key: str, text: str, segments: list[Segment], warnings: list[str],
                        usable: bool = True, quality: str | None = None, evidence: dict | None = None,
                        source: str | None = None) -> int:
        quality = quality or ("rejected" if not usable else "needs_review" if warnings else "completed")
        with self.transaction() as conn:
            return conn.execute(
                "INSERT INTO transcripts(video_id, url, title, duration, language, requested_language, method,"
                " model, settings_key, text, segments, warnings, usable, created_at, quality, policy, evidence, source)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (video_id, url, title, duration, language, requested_language, method, model, settings_key, text,
                 json.dumps([s.to_dict() for s in segments], ensure_ascii=False),
                 json.dumps(warnings, ensure_ascii=False), int(quality != "rejected"), time.time(), quality,
                 POLICY, json.dumps(evidence or {}, ensure_ascii=False),
                 zlib.compress(source.encode("utf-8", "replace")) if source else None)).lastrowid

    def has_audio_candidate(self, video_id: str, model: str) -> bool:
        return bool(self.one("SELECT 1 FROM transcripts WHERE video_id=? AND model=? AND method='whisper'"
                             " AND policy=? AND usable=1 AND hidden=0 LIMIT 1", (video_id, model, POLICY)))

    def find_cached(self, video_id: str, language: str, force_audio: bool, model: str,
                    settings_key: str | None) -> dict | None:
        """Newest transcript that satisfies the requested settings."""
        # Transcripts made under older checks and cleanup stay in the library but are not reused.
        for row in self.all("SELECT id, title, duration, language, requested_language, method, model, settings_key "
                            "FROM transcripts WHERE video_id=? AND usable=1 AND hidden=0 AND policy=? "
                            "ORDER BY id DESC", (video_id, POLICY)):
            if row["method"] == "whisper":
                if row["model"] != model or row["settings_key"] != settings_key:
                    continue
            elif force_audio:
                continue
            if language == "auto":
                if row["requested_language"] != "auto":
                    continue
            elif row["requested_language"] != language and base_language(row["language"]) != base_language(language):
                continue
            return row
        return None

    def transcript(self, transcript_id: int) -> dict | None:
        row = self.one("SELECT * FROM transcripts WHERE id=?", (transcript_id,))
        return decode_transcript(row) if row else None

    def transcript_source(self, transcript_id: int) -> str | None:
        """The captions or recognition output as received, before any cleanup."""
        row = self.one("SELECT source FROM transcripts WHERE id=?", (transcript_id,))
        return zlib.decompress(row["source"]).decode("utf-8") if row and row["source"] else None

    def remove_transcript(self, transcript_id: int, permanent: bool = False) -> tuple[bool, list[dict]]:
        """Remove a transcript from the library.

        While a batch still uses it, it is only hidden. ``permanent`` deletes it anyway and marks the
        videos that lose their only result, so that no batch reports a success without a transcript.
        Returns (hidden, affected items).
        """
        with self.transaction() as conn:
            used = self.all("SELECT id, batch_id FROM items WHERE transcript_id=? OR rejected_id=?",
                            (transcript_id, transcript_id))
            if used and not permanent:
                conn.execute("UPDATE transcripts SET hidden=1 WHERE id=?", (transcript_id,))
                return True, used
            now = time.time()
            conn.execute("UPDATE items SET status='failed', error_category='transcript_deleted', error_detail=NULL,"
                         " cached=0, progress=NULL, updated_at=? WHERE transcript_id=? AND status='completed'",
                         (now, transcript_id))
            conn.execute("UPDATE items SET transcript_id=NULL, method=NULL, updated_at=? WHERE transcript_id=?",
                         (now, transcript_id))
            conn.execute("DELETE FROM transcripts WHERE id=?", (transcript_id,))
            return False, used

    def purge_hidden(self) -> None:
        """Delete hidden transcripts that no batch needs any more."""
        self.execute("DELETE FROM transcripts WHERE hidden=1"
                     " AND id NOT IN (SELECT transcript_id FROM items WHERE transcript_id IS NOT NULL)"
                     " AND id NOT IN (SELECT rejected_id FROM items WHERE rejected_id IS NOT NULL)")


LEGACY_NOTE = "Created by an earlier version: not re-checked by the current quality rules."


def stored_warnings(warnings: str | None, policy: int | None) -> list[str]:
    found = json.loads(warnings) if warnings else []
    return [LEGACY_NOTE, *found] if policy is not None and policy < 2 else found


def stored_provenance(provenance: str | None, method: str, policy: int | None) -> str | None:
    """Manual captions chosen by earlier versions were not verified to be in the spoken language."""
    if method == "manual_captions" and policy is not None and policy < 2:
        return "unverified"
    return provenance


def decode_transcript(row: dict) -> dict:
    evidence = json.loads(row.get("evidence") or "{}")
    provenance = stored_provenance(evidence.get("provenance"), row["method"], row.get("policy"))
    if provenance:
        evidence["provenance"] = provenance
    return {**{k: v for k, v in row.items() if k != "source"}, "segments": json.loads(row["segments"]),
            "warnings": stored_warnings(row["warnings"], row.get("policy")), "evidence": evidence}
