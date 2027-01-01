# Protect and restore TranscribAll data

## Before an upgrade

1. Let active work finish or pause it. Close the backend with Ctrl+C in the start window and wait for it to exit. Closing the browser leaves the backend running.
2. Locate the data folder. The default is `data` inside the TranscribAll folder. A custom `TRANSCRIBALL_DATA` overrides it. Preserve a private copy of the entire stopped folder, including any `transcriball.db-wal`, `transcriball.db-shm` and journal files. Keep this set together. A WAL may contain committed changes absent from the main file. Keep the previous application version available.
3. Allow room for a second database and migration writes. Start the new version. Schema 1 or 2 upgrades to 3. The first upgrade creates `transcriball.db.v1.bak` or `transcriball.db.v2.bak` in the same folder. Schema 3 needs no upgrade. Backups include private transcripts even after later deletions.

During migration TranscribAll holds a SQLite writer reservation, copies the committed state through SQLite, closes the copy and checks it as a standalone file. It verifies integrity, foreign keys, the old version and columns, schema definitions and all rows against the source before publishing the copy in one rename. Existing copies must pass the same comparison. A failed migration rolls back.

## When startup stops at backup verification

Keep the source, suspect backup and sidecars. Check free space and permissions. With the app stopped and the full folder preserved separately, move the suspect **backup and its own sidecars** to a different private folder. Leave the original database and its own WAL and SHM together. Retry only if you know this is the correct source. The app must create and verify a fresh backup before making changes. If integrity checks still fail, stop and recover from a known good copy. Never use an empty file as a replacement.

## Restore a verified migration backup

Use a backup whose origin and date you know. Restoring gives you the batches, versions and settings from before the upgrade. Later work remains in the original folder. A backup cannot be authenticated against a lost source.

1. Stop the backend and preserve the whole current folder as above. Choose a **new, nonexistent** destination with an existing parent. Do not reuse a directory containing an older database. Keep the original folder untouched throughout the drill.
2. Open PowerShell in the TranscribAll folder (the one with `start.bat`). Choose 1 or 2 according to
   the backup name. Adjust the paths if your data is elsewhere.

```powershell
$root = (Get-Location).Path
$schema = 1
$backup = "$root\data\transcriball.db.v$schema.bak"
$recovered = "$root\restored-v$schema"
Set-Location "$root\backend"
& ..\.venv\Scripts\python.exe -m transcriball.recovery $backup $recovered $schema
if ($LASTEXITCODE -ne 0) { throw 'Restore stopped. Preserve both folders.' }
```

3. Expect “Verified and restored” and one file named `transcriball.db` in the new folder. The helper refuses existing destinations and backup sidecars. It checks the old schema, integrity and links, then verifies the staged copy before publishing. Never add WAL, SHM or journal files from another database. An unsuccessful attempt can leave an empty directory. Pick a fresh name for the next attempt.
4. To roll back, run the matching previous app version against the new folder. To retry the upgrade with this candidate, run the following in the same PowerShell session. **The candidate will upgrade the restored file again.** Check that any unfinished work is still authorised before starting because running batches resume.

```powershell
Set-Location $root
$env:TRANSCRIBALL_DATA = $recovered
.\start.bat
```

5. Verify batch counts, a known transcript, its warnings and an export. Stop with Ctrl+C. The variable applies to this shell and its children. Set it to the desired directory before each subsequent launch. A separate new shell normally uses the original folder unless a persistent override exists.

For a routine full-folder backup of schema 3, restore the entire matching stopped database set into an unused directory and follow steps 4 and 5 with that path. The migration helper only accepts standalone schema 1 and 2 backups.

## Temporary storage faults

Free space or restore write permissions. The maintenance timer retries orphan recovery and batch completion each second. A recovered item waits the configured retry delay. Timing counters can miss ticks. If the server stopped, restart it after restoring storage. Check the batch and any failed items before retrying. A committed transcript and its batch link are one transaction. SQLite WAL with NORMAL synchronization cannot guarantee the last commits survive sudden power loss.
