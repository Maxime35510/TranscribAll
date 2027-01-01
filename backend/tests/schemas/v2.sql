-- Exact schema of commit 47f1909 (user_version 2), for migration tests.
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
    active_seconds REAL NOT NULL DEFAULT 0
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
    source BLOB                                    -- compressed captions or recognition output before cleanup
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
