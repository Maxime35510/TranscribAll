# Changelog

## 1.0.0 release candidate 2

### Exports

- ZIPs can be saved straight to a local folder, chosen with the Windows folder picker or by pasting
  a path, on demand or automatically when a batch finishes. Existing files are never replaced.
- Batch setup and settings are shorter, with the rarely used options under Advanced.

### Fixes

- Migration and restore now stop promptly when the data folder refuses new files.

- A folder that refuses new files, such as `C:\Program Files`, is reported at once. Before, the
  request never ended and blocked all later exports.
- A default export folder that has become unavailable no longer blocks other settings, or batches
  that do not save automatically.
- Saving a ZIP needs room for the ZIP only, not the free-space reserve kept for audio.
- Paths in double quotes, as copied from Explorer, are accepted.
- Saving by hand after a failed automatic save clears the failure.
- Skipped and cancelled videos are counted on the batch and history pages.
- Unfinished and temporary export files are named `transcriball-…`.
- The installer tests no longer depend on how the shell looks up programs.

## 1.0.0 release candidate 1

### Transcription and review

- Audio retrieval now requires a separate audio stream. The download stage rechecks authorisation and reports unavailable audio instead of downloading video.
- Track selection accounts for automatic dubs with their own original-caption label. Version comparison shows the same language provenance as preview and the queue.
- The decoder counts actual samples for both raw and levelled input. An unexpectedly long file switches to incremental processing. Times in a part stay within its sample boundaries.
- Warm workers reload changed model snapshots, record the revision actually used and reject mixed revisions within a recording. Caption-only jobs avoid loading the model runtime for cache checks.
- Levelling remains on by default. Retry options, previous versions, version selection and optional human checks are retained.

### Exports and recovery

- Batch and library ZIPs allocate unique final names including review and version suffixes. Duplicate titles, Unicode, device names, reserved report names and long filenames are covered.
- TXT, clipboard and ZIP transcripts keep the method, automatic quality, human verification, notes and warnings even when descriptive headers are off. Rejected attempts stay out of these exports.
- The maintenance timer retries orphan recovery and batch completion after temporary storage errors. Failed time accounting no longer prevents those operations.
- Schema 1 and 2 upgrades require a verified standalone pre-upgrade copy. A [restore helper](docs/RECOVERY.md) verifies the copy and writes to a new directory.

### Windows

- Startup reserves the loopback port, handles duplicate launches and opens the browser after server readiness. Startup failures keep their exit status and show a console message.
- Setup checks imports and dependencies after optional GPU installation. Update respects runtime constraints and reports GPU upgrade or missing build tool failures.
- Browser tests wait for shutdown, retry locked file removal and distinguish cleanup failures from workflow failures.

### Upgrade notes

Cache policy 4 excludes earlier results from automatic reuse. Existing transcripts remain readable and exportable according to their quality. Keep a private backup before upgrading; see [docs/RECOVERY.md](docs/RECOVERY.md).
