# TranscribAll architecture

Local-first: one Python process on `127.0.0.1` serves the API, the WebSocket and the built
React app. SQLite is the source of truth; the browser is only a view, so closing it does not
stop work.

```
Browser (React) ── REST + WebSocket ── FastAPI
                                         │
                                   Pipeline (asyncio)
        metadata workers → caption workers → audio workers → Whisper worker (1)
                │                 │               │                │
              yt-dlp            yt-dlp          yt-dlp       Faster-Whisper
                                         │
                                  SQLite (WAL) + data/temp
```

## Backend modules (`backend/transcriball`)

| Module | Responsibility |
|---|---|
| `urls.py` | Parse, validate, canonicalise and deduplicate YouTube URLs |
| `captions.py` | Parse json3 / VTT captions, remove proven rolling duplicates, build text |
| `annotations.py` | The sound descriptions that are not speech |
| `quality.py` | Completed, needs review or rejected, with the evidence for it |
| `youtube.py` | yt-dlp provider: metadata, track selection, captions, temporary audio |
| `whisper_engine.py` | Model cache/download, device selection, transcription |
| `loudness.py` | Evens out the volume before Whisper hears the audio |
| `hardware.py` | CPU, RAM, GPU, CUDA detection |
| `pipeline.py` | Stage queues, retries, pause/cancel, recovery, rate limiting |
| `engine_process.py` | The child process that runs Whisper, and its supervisor |
| `stats.py` | Progress, and an ETA from measured work of the same kind |
| `export.py`, `filenames.py` | TXT and ZIP generation with Windows-safe names |
| `destinations.py` | Local folder validation, Windows folder actions and non-replacing ZIP saves |
| `netguard.py` | Where outgoing connections may go |
| `redact.py` | Removes secrets and local paths from stored error text |
| `api.py`, `main.py` | HTTP/WebSocket API, local-only security, static files |

## Item lifecycle

```
pending → metadata → caption_queued → captions ─┬→ completed
                                                └→ audio_queued → downloading
                                                   → transcribe_queued → transcribing → completed
any stage → failed | skipped | cancelled ; transient failure → pending (after backoff)
```

Every claim increments `items.run_id`. A stage may only write its result if the `run_id` still
matches, so a skip, cancel or retry issued while work is running can never be overwritten.
Temporary files, progress, timing and in-memory context belong to `(item_id, run_id)`.

The status above says how processing ended. Quality is separate (`transcripts.quality`:
`completed`, `needs_review`, `rejected`) and the interface combines them. A rejected attempt is
kept in `items.rejected_id`.

A retry keeps `items.transcript_id` until a new transcript is saved; the transcript and the link
are written in one transaction. Removing a transcript that a batch uses only hides it.
`transcripts.policy` is the version of the checks and cleanup; older rows are not reused as cache.
`transcripts.source` holds the captions or recognition output before cleanup. Exports read one
snapshot on their own connection. ZIP names are allocated after all suffixes, with normalized
case-insensitive keys and a UTF-16 budget. Ordinary downloads and Copy share the TXT formatter.
The original source endpoint is separate. The versions list applies the same legacy provenance
rules as the library and preview.

**Reads.** Pages and exports read on separate read connections, which are reused, so they never wait
for a writer. A read limited to one batch or one page runs on the event loop, because handing it to a
thread doubled response times under load. Searches, reads across many batches and exports run in
threads.

## Security boundaries

**Who may ask.** The server listens on 127.0.0.1 only. `Host` must be `127.0.0.1`, `localhost` or
`[::1]` with an optional valid port. A request that changes something, and a WebSocket, must have
no `Origin` or the server's own. Requests a browser marks as `cross-site` or `same-site` (which
includes other ports of this machine) cannot reach the API. Request bodies are limited to 12 MB
while they arrive.

**No session token (evaluated).** A per-launch token would have to be handed to the page by this
server, so any local program could fetch the page and read it; against other web sites the rules
above already apply to every request and WebSocket that a current browser sends. The token would
add protection only for a browser that sends neither `Origin` nor `Sec-Fetch-Site`. Reconsider it
if the server is ever reachable beyond this machine.

**Limit: other Windows accounts.** Loopback is shared by every account on the computer. A program
under another signed-in account can use the server while it runs: read transcripts, change settings,
and save ZIPs to any folder the server's account may write. Closing this needs authentication that
the start script hands to the browser alone, which the interface does not have.

**Where requests go** (`netguard.py`). While yt-dlp works, every name it resolves in that thread
must give only public addresses, redirects included, and caption connections are limited to
`*.youtube.com` on port 443. Not covered: the destination behind a configured proxy (only the
first and final URL are checked), FFmpeg when yt-dlp uses it for a streaming format, Node when it
runs YouTube's challenge script, and a transport that resolves names itself (`curl_cffi`, which is
not installed by this project). yt-dlp may follow redirects that the guard permits on any public
host for metadata and audio, which come from hosts this program cannot list.

**Request rate.** A paced request is one yt-dlp operation, which makes several HTTP requests of its
own and retries twice; `Retry-After` is not visible to this program. At least 0.5 s between
operations whatever the setting. A rate limit starts a
cool-down that doubles; it takes five successful requests sent after the limit to step back once,
and resuming a batch does not reset it.

**Dependencies.** `constraints.txt` pins the tested versions (not file hashes); `update.bat` moves
only yt-dlp past them. Model files are compared, before loading, with the sizes and hashes the Hub
listed when they were downloaded. That finds damage or later changes, not a Hub that served bad
files; a model cached without such a listing is not compared.

## Local batch exports

The API snapshots the destination and automatic saving preference in the existing batch options
JSON. Older batches retain browser downloads. A completion wakes the automatic export task, which
also checks for pending work on startup. Writes to the result are conditional on the batch still
being complete with the same finish time. A retry that completes clears the prior result. A save
already marked in progress on restart is reported as interrupted to prevent duplicate exports.

Browser downloads and local saves share the export queue, database snapshot and ZIP builder.
Only transcription options enter the ZIP report. The local writer checks the destination again,
writes a temporary file on that drive, flushes it and checks the remaining space before publishing
with a non-replacing rename on Windows. The folder picker and Explorer require explicit local POST
requests. Neither runs during automatic export. The picker is a modal Windows dialog in a thread of
the server, so shutdown waits until it is closed.

Temporary files are created with `os.O_EXCL` under a random `transcriball-` name, at most three
attempts. Do not use `tempfile` in a user's folder: on Windows it treats "access denied" as a name
collision and retries about two billion times.

A folder is checked when the export choice changes and again before every save. An unavailable saved
folder stops neither other settings nor batches without automatic saving. A save by hand replaces a
failed automatic result, never a successful one.

## Progress, time and recovery

The estimate of work left adds two parts: videos expected to use captions at the measured time
each, divided by the caption workers, and audio still to recognise at the measured time per second
of media. It is shown only once three videos of the kind needed have finished (or ten minutes of
audio have been recognised), and counts no waiting. It is a rough figure: speed changes with the
recording, the model and the device.

Each batch's run time is split into working, paused, waiting behind another batch, waiting to
retry and rate-limit cool-down. Time while the application is closed is not counted. Percentages
are rounded down, so 100 means every video has reached an end.

The interface treats "the server answers" and "live updates arrive" separately. A failed fetch is
retried with growing delays; when the connection returns, every page fetches again; without a
WebSocket, live pages are polled every 5 seconds.

## Key decisions

- **Captions first.** Manual captions in the spoken language, then original-language automatic
  captions. Tracks marked as machine translations are excluded. A manual track whose language cannot be
  confirmed is labelled unverified. A broken track falls back to the next one; rate limits, bot
  checks and restrictions stop the attempt.
- **Track identity.** An automatic dub can have its own `-orig` caption key. Use the original audio
  format's language, falling back to reported language or a unique original caption language.
  Exclude explicit translations. Ambiguous automatic originals without a language are skipped.
- **Audio is opt-in.** Temporary audio is only fetched when the user has confirmed they are
  authorised to access it (per batch or per video). The download stage checks again. The yt-dlp selector
  requires an audio codec and no video codec, prefers the original track, excludes labelled dubs
  and refuses ambiguous alternatives. There is no multiplexed fallback or format probing.
- **Cache policy 4.** A lookup reads matching metadata without transcript bodies. Model inspection
  runs off the event loop only for potential audio hits. The child records the loaded Hub revision
  and a fingerprint of local file identities, sizes and timestamps. A changed fingerprint reloads
  the model and cannot be combined with earlier parts. Published hashes, where available, are a
  separate cold-load check. An unchanged file stamp is trusted for local reuse.
- **One Whisper job at a time**, with the model kept loaded between videos.
- **Recognition runs in a child process** (`engine_process.py`), so that a native crash or hang
  cannot stop the server. It is started on the first job, reused, and closed after ten idle
  minutes. It is replaced if it dies, stops sending heartbeats for 60 s, or reports no progress for
  15 minutes; a job that was not on the CPU is then repeated once on the CPU with a note, and the
  GPU stays off for that model until the settings are saved or the application restarts. A
  cancelled job that does not stop within 20 s ends the process. The child exits if the server
  disappears.
- **Volume levelling, selectable.** Whisper scales a recording to its loudest moment and silently
  drops much quieter speech. `loudness.py` raises it first, following the loudest half second
  within two seconds, without raising the noise floor, and with a soft limiter. It cannot tell a
  distant voice from a quiet speaker, so it can be turned off globally or per retry.
- **GPU with CPU fallback.** A resident model is reused if there is room for its working memory;
  otherwise it is unloaded before free memory is measured. Unknown memory means CPU. A caught CUDA runtime
  error can repeat the current part on CPU. A lost GPU worker can repeat the job once on CPU.
  Neither path guarantees recovery from a driver or system failure.
- **Long recordings** (`audio.py`). Decoding always counts 16 kHz samples in blocks. A short
  recording buffers up to 15 minutes plus a decoder block before switching to parts. Longer
  recordings are split into parts of about 10 minutes at the longest pause of each
  part's last minute (the quietest point if there is none). A cut can change words.
  Segment and detected speech times are clipped to each part and shifted by its exact sample
  offset. The language detected in the
  first confident part is used for the rest. Levelling sees 10 s either side of a part; its
  estimate of the background is per part rather than per recording.
- **Models are local.** All required files are verified before loading, so no library fetches a
  missing one on its own. Downloads happen only on request, without token or telemetry.
- **Outbound requests** are checked for pause and cancellation after the wait for a request slot,
  immediately before they are sent.
- **One run per video.** A new run does not start while another copy of the video is in any stage
  of a running batch; it then takes the cached result. Paused copies block nobody.
- **Temporary audio** lives in `temp/<item>-<run>`. It is removed by its own run after the thread
  using it has ended (a shutdown waits up to 10 s), swept every 30 s if abandoned, and capped at
  six files.
- **Storage faults.** The maintenance timer isolates orphan recovery, reconciliation, temporary
  cleanup and time accounting. Every tick checks terminal batches even if a worker failed to
  update their summary. Timing is best effort. See [backup and restore](RECOVERY.md).
- **Restart safety.** On start-up every in-flight item returns to `pending`; completed work is
  untouched and running batches resume.
- **Rate limits** trigger a global cool-down; a bot check or repeated limits pause all batches.

## Website and browser processing

The static site validates links locally and saves a TXT. A quality comment selects a preset. It cannot authorize audio. Import and authorization happen in the Windows app. There is no public-to-local API or change to origin checks.

An [embedded player](https://developers.google.com/youtube/iframe_api_reference) provides playback controls without raw audio access. [Caption download](https://developers.google.com/youtube/v3/docs/captions/download) requires editing permissions. Browser reads require [CORS permission](https://developer.mozilla.org/en-US/docs/Web/HTTP/Guides/CORS). Respect [YouTube policies](https://developers.google.com/youtube/terms/developer-policies). Access may fail even for authorized users.

[GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits) hosts static assets (1 GB published site, soft 100 GB monthly bandwidth limit). A [free Cloudflare Worker](https://developers.cloudflare.com/workers/platform/limits/) has a 10 ms CPU budget per request and introduces remote processing. Neither provides a suitable free private YouTube transcription server.

For local files a worker uses [Transformers.js](https://huggingface.co/docs/transformers.js/en/index) and ONNX Runtime Web with WebGPU or WebAssembly. The browser must decode the file. Recordings are cut in a quiet moment every 18 to 28 seconds. For each part the model's scores for its first token give the language and the chance that nobody is speaking: Transformers.js would otherwise assume English, and Whisper writes sentences for noise. Parts above 50% for "no speech" are left out and named. Text that repeats itself is redone with a repetition limit and marked. Missing words cannot be noticed. Review drafts carefully.

Word error rate measured on 2 January 2027 in Edge 160 on a Core i7-1065G7, CPU mode, language detected automatically:

| Recordings | English | French |
|---|---|---|
| 25 short clips of read speech (FLEURS) | 9% | 29% |
| The same clips with added noise (10 dB) | 14% | 47% |
| 5 files of almost 3 minutes, joined from read clips | 11% | 30% |
| 2 meeting extracts (AMI) | 35%, mostly missing words | not measured |

The language was right in all 112 files. Single files went far above the average, up to 119%. WebGPU gave similar text and was slower on the one GPU tried (Intel Iris Plus), so CPU is the default.
