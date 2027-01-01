"""F5: a run keeps the configuration it started with, and the cache only reuses an equal one."""
import sqlite3
from pathlib import Path

from transcriball.db import LEGACY_NOTE, Database

V2 = (Path(__file__).parent / "schemas" / "v2.sql").read_text(encoding="utf-8")


def settings(harness, **changes):
    harness.pipeline.settings = harness.pipeline.settings.model_copy(update=changes)


async def test_f5_a_fast_result_is_not_reused_by_a_higher_beam_profile(harness):
    settings(harness, fast_model="small", balanced_model="small")
    harness.provider.add("vid00000000", manual=False)
    harness.batch(audio_authorized=True, profile="fast")
    await harness.drain()
    second = harness.batch(audio_authorized=True, profile="balanced")
    await harness.drain()
    assert [c["beam_size"] for c in harness.engine.calls] == [1, 5]
    assert not harness.item(second)["cached"]
    third = harness.batch(audio_authorized=True, profile="balanced")
    await harness.drain()
    assert len(harness.engine.calls) == 2 and harness.item(third)["cached"]


async def test_f5_another_model_revision_is_not_the_same_result(harness):
    harness.provider.add("vid00000000", manual=False)
    harness.engine.model_revision = lambda model: "aaaa"
    harness.batch(audio_authorized=True)
    await harness.drain()
    harness.engine.model_revision = lambda model: "bbbb"
    again = harness.batch(audio_authorized=True)
    await harness.drain()
    assert len(harness.engine.calls) == 2 and not harness.item(again)["cached"]


async def test_f5_settings_changed_while_waiting_do_not_alter_the_run(harness):
    harness.provider.add("vid00000000", manual=False)
    batch = harness.batch(audio_authorized=True)
    await harness.pipeline.process("metadata", harness.pipeline.claim("metadata"))  # the run has started
    settings(harness, balanced_model="medium", vad_filter=False, audio_preprocessing="none", device="cpu")
    await harness.drain()
    call = harness.engine.calls[0]
    assert (call["model"], call["vad"], call["preprocessing"], call["device_preference"]) == (
        "small", True, "level", "auto")
    row = harness.db.one("SELECT model, settings_key FROM transcripts WHERE id=?",
                         (harness.item(batch)["transcript_id"],))
    assert row["model"] == "small" and "beam=5" in row["settings_key"] and "vad=1" in row["settings_key"]


async def test_f5_a_retry_takes_the_current_settings_and_can_choose_a_model(harness):
    harness.provider.add("vid00000000", manual=False)
    batch = harness.batch(audio_authorized=True)
    await harness.drain()
    harness.pipeline.retry(harness.item(batch)["id"], use_audio=True, profile="high")
    await harness.drain()
    assert [c["model"] for c in harness.engine.calls] == ["small", "large-v3"]


def test_a_schema_2_database_is_upgraded_and_backed_up(tmp_path):
    path = tmp_path / "two.db"
    conn = sqlite3.connect(path)
    conn.executescript(V2)
    conn.execute("PRAGMA user_version=2")
    conn.execute("INSERT INTO batches(name, options, created_at) VALUES ('Old', '{}', 1)")
    conn.execute(
        "INSERT INTO transcripts(id, video_id, url, requested_language, method, text, segments, created_at,"
        " quality, policy, evidence) VALUES (1,'vid00000001','u','auto','manual_captions','hi','[]',1,"
        " 'completed',2,'{\"provenance\": \"original\"}')")
    conn.execute("INSERT INTO items(batch_id, position, video_id, url, status, transcript_id, updated_at)"
                 " VALUES (1,0,'vid00000001','u','completed',1,1)")
    conn.commit()
    conn.close()
    db = Database(path)
    try:
        assert db.one("PRAGMA user_version")["user_version"] == 3
        row = db.transcript(1)
        assert (row["quality"], row["verified_at"], row["evidence"]["provenance"]) == ("completed", None, "original")
        assert db.one("SELECT run_config FROM items")["run_config"] is None
    finally:
        db.close()
    backup = sqlite3.connect(tmp_path / "two.db.v2.bak")
    assert backup.execute("PRAGMA user_version").fetchone()[0] == 2
    backup.close()
    Database(path).close()


async def test_f5_an_older_check_policy_is_kept_but_not_reused_or_mislabelled(harness):
    harness.provider.add("vid00000000")
    batch = harness.batch()
    await harness.drain()
    harness.db.execute("UPDATE transcripts SET policy=2")  # made by Phase 4A
    again = harness.batch()
    await harness.drain()
    assert not harness.item(again)["cached"]
    old = harness.db.transcript(harness.item(batch)["transcript_id"])
    assert old["usable"] and LEGACY_NOTE not in old["warnings"]
