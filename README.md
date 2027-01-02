<p align="center"><img src="docs/images/logo.svg" width="68" alt=""></p>

# TranscribAll

Made by Lou-Ming. [GitHub](https://github.com/maxime35510) · [LinkedIn](https://www.linkedin.com/in/lou-ming-dastot/)

[![Release candidate](https://img.shields.io/badge/Windows-v1.0.0--rc.2-6355d8)](https://github.com/maxime35510/TranscribAll/releases/tag/v1.0.0-rc.2)
[![MIT license](https://img.shields.io/badge/license-MIT-217854)](LICENSE)
[![Verify and publish](https://github.com/maxime35510/TranscribAll/actions/workflows/verify.yml/badge.svg)](https://github.com/maxime35510/TranscribAll/actions/workflows/verify.yml)

Turn a list of YouTube links into a ZIP of individual text transcripts on Windows. Start with captions and use local Faster-Whisper for authorized audio.

**[Download for Windows](https://github.com/maxime35510/TranscribAll/releases/download/v1.0.0-rc.2/TranscribAll-1.0.0-rc.2.zip)** · [SHA-256](https://github.com/maxime35510/TranscribAll/releases/download/v1.0.0-rc.2/TranscribAll-1.0.0-rc.2.zip.sha256) · [Website](https://maxime35510.github.io/TranscribAll/) · [Workspace](https://maxime35510.github.io/TranscribAll/#workspace) · [Changelog](CHANGELOG.md)

**Version 1.0.0, release candidate 2.** Installation and update on a clean Windows computer have not
been validated yet; see [Known limitations](#known-limitations).

![Batch progress, review counts and ZIP export with synthetic workshop data](docs/images/batch.png)

*Running application with simulated inputs. The displayed times do not measure transcription speed. The website runs independently of the local application.*

## From links to transcripts

| You have | Use | What happens |
|---|---|---|
| A short audio or video file of your own | [Website](https://maxime35510.github.io/TranscribAll/#media), experimental | A draft is made in your browser. Nothing is uploaded |
| A list of YouTube links | [Website](https://maxime35510.github.io/TranscribAll/#youtube) | Check TXT, CSV or pasted links. Copy unique links for Windows or save an import file |
| YouTube videos to transcribe | The Windows app | Captions first, then local recognition if you authorize audio |

**YouTube transcription requires Windows.** Run `start.bat`, open **New batch**, paste the copied links or import the links-only TXT, then choose the quality and **Start transcribing**. The site cannot launch rc.2 or apply a quality preference. Audio access requires separate authorization.

**Browser files** stay on your device. Approve the first download of Whisper Base and its runtime (about 110 MB), then check and edit drafts before copying or exporting TXT or ZIP. Use up to four files, each up to 25 MB and three minutes. Reloading discards drafts. See [website architecture and tests](docs/WEB.md) and the [privacy policy](https://maxime35510.github.io/TranscribAll/#privacy).

## Features

- Import TXT, CSV or pasted links, validate entries and remove duplicates.
- Pause, resume or retry individual videos. Keep earlier transcripts and compare versions.
- Inspect uncertain passages, mark human checks and keep quality warnings in exports.
- Run on CPU or use a compatible NVIDIA GPU. Download models only after confirmation.
- Choose a default folder, save automatically or download the ZIP from your browser.

<details>
<summary>See the light theme and export settings</summary>

![Settings with synthetic defaults](docs/images/settings.png)

</details>

TranscribAll is an independent project. It is not affiliated with or endorsed by YouTube, Google,
OpenAI or NVIDIA.

## Requirements

| Component | Purpose | Install |
|---|---|---|
| Windows 10/11 | | |
| Python 3.11 or newer | backend | `winget install Python.Python.3.12` |
| Node.js LTS | builds the interface; yt-dlp also needs it to read YouTube | `winget install OpenJS.NodeJS.LTS` |
| FFmpeg | used by yt-dlp | `winget install Gyan.FFmpeg` |
| Microsoft Visual C++ runtime (x64) | speech recognition libraries; many PCs already have it | [Microsoft download](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist) |
| NVIDIA GPU (optional) | faster audio transcription | current driver |

**rc.2 setup does not check for the Visual C++ runtime.** Without it, setup reports success but audio
transcription cannot start. Install it first if you are not sure you have it.

No paid API, Docker, Redis or external database. Setup needs an internet connection.

## Install, start, update

[Download the release ZIP](https://github.com/maxime35510/TranscribAll/releases/download/v1.0.0-rc.2/TranscribAll-1.0.0-rc.2.zip). Compare its [published SHA-256](https://github.com/maxime35510/TranscribAll/releases/download/v1.0.0-rc.2/TranscribAll-1.0.0-rc.2.zip.sha256) with `Get-FileHash .\TranscribAll-1.0.0-rc.2.zip -Algorithm SHA256`. Extract the ZIP into a writable folder of your choice. Open the extracted TranscribAll folder.

1. Double-click **`setup.bat`**. It creates `.venv` in this folder (your global Python is not
   changed), installs the packages at the versions in `backend/constraints.txt` and builds the
   interface. With an NVIDIA GPU it asks before downloading the CUDA libraries (about 1.2 GB).
   The versions were tested with Python 3.11, which setup prefers.
2. Double-click **`start.bat`**. After the backend is ready your browser opens at <http://127.0.0.1:8765>.
   Keep the window open while you work. Closing the *browser* does not stop processing.
3. Run **`update.bat`** from time to time. It upgrades yt-dlp and keeps everything else at the
   tested versions. YouTube changes often; an outdated yt-dlp is the most common reason downloads
   or captions stop working.

Use `start.bat --port 9000` for another port or `start.bat --no-browser` for manual opening.
A second launch on the same port reuses the running server. Another port cannot open the same
data folder while it is locked. If startup fails, read the console and the data folder’s logs.

For developers: `python -m pytest` in `backend`, `npm run build` in `frontend`, and then
`npm run test:ui` there (real mouse and keyboard input in headless Edge or Chrome against a mocked
backend).

## Quick start

1. **New batch**: drop a `.txt` (one link per line, `#` starts a comment) or `.csv`, or paste links.
   Standard, `youtu.be`, Shorts, embed and finished livestream links work. Playlists and channels
   do not. Duplicates are removed by video ID.
2. Choose **Fast**, **Balanced** or **High accuracy**. Quality applies to audio transcription.
   Tick the audio authorisation box only if you have permission. Open **Advanced batch options**
   to change the name, spoken language, export destination or transcript reuse preferences.
3. Click **Start transcribing**. Once a transcript is available, **Export ZIP** saves a snapshot
   even while other videos are running. An imported list named `Lectures.txt` gives you a batch
   called `Lectures` and a ZIP called `Lectures.zip`, subject to Windows filename limits.

### Where ZIPs go

By default the browser downloads the ZIP. To save directly, open **Settings**, use **Browse**
or enter the full path to an existing local folder, then **Save changes**. **Advanced Settings**
contains model downloads, processing controls, TXT formatting and theme selection.

- Turn on automatic ZIP saving for new batches or just for one batch. The folder and automatic
  choice are remembered with the batch. Changing defaults does not redirect an existing batch.
- Leave the backend running. When the batch completes, even with the browser closed, it saves
  the ZIP including the report, failed links and any transcripts needing review. Cancelled batches
  do not trigger a save. Finishing another retry creates a new snapshot.
- **Save As** lets you change the name and folder for one save. **Open output folder** opens
  Explorer. Browser download remains available. For local saves, conflicts get numbered copies
  such as `Lectures (2).zip`. Review the saved path or any error on the batch page.
- Use a writable local or removable drive with room for the ZIP. The free-space reserve in Settings
  applies to temporary audio, not to exports. Network shares, linked folders and the private data
  directory are excluded.
- If the Windows picker is unavailable, paste a path; the quotes added by Explorer's **Copy as path**
  are accepted. Close the picker before stopping the backend,
  which waits for it.
- If a saved default folder is gone (an unplugged drive, for example), other settings can still be
  changed and batches can still start with automatic saving turned off.
- If a save is interrupted, check the folder before trying again. A crash may leave an unfinished
  file named `transcriball-….part`, which is safe to delete.

### How a transcript is obtained

1. Author captions in the spoken language when known. An uncertain manual track is labelled unverified.
2. YouTube's automatic captions, in the spoken language. Tracks marked as machine translations are skipped.
3. Faster-Whisper on the audio, **only if you tick "I am authorised to access the audio"**.

### What the result means

| Status | Meaning |
|---|---|
| Completed | The automated checks found nothing. **This does not mean the text is accurate or complete.** |
| Needs review | Kept and usable, with a reason to check it: a gap, doubtful language, low confidence, odd timing. |
| Rejected | Far too little text, corrupt or looping. Kept for inspection, never exported. |
| Failed | No transcript. |

With captions, only their timing can be checked; nothing is compared with the audio. With audio,
the text is also compared with the speech a detector finds. That comparison is weak evidence: in a
test with 17 damaged recordings that had played no part in setting the checks (lost sentences,
quiet or competing speakers, music, mixed or wrongly selected language), **only 9 were marked**.
Sentences the detector does not hear leave no trace. In tests on very noisy recordings, transcripts
that were mostly wrong still passed. Names, numbers and dates are never verified.

A transcript therefore carries four separate statements: that processing worked, what the
completeness checks found, how unsure the recogniser was, and whether **you** have checked it (a
button in the preview; it changes nothing in the text). Proofread anything important.

To try again, retry an audio transcription with another model, volume treatment or silence filter.
Earlier versions are kept; the preview lists them, shows the words in which two differ, and lets
you choose which one the batch uses. Nothing picks a "better" version for you, and no video is
transcribed twice unless you ask.

TranscribAll only requests audio-only streams for recognition. If the original audio cannot be
selected it stops with an error. It never falls back to downloading video. Track identification
depends on YouTube metadata, including its labels for original and dubbed tracks.

YouTube's terms restrict downloading. Only enable audio access for content you own or are
otherwise permitted to use. TranscribAll never signs in, uses no cookies, and does not try to get
around private, age-restricted or bot-check barriers.

### Long recordings and limits

Audio transcription accepts recordings of up to 240 minutes (changeable in Settings, at most 720).
Over 15 minutes the audio is decoded a little at a time and recognised in parts of about 10
minutes. The decoder also checks the actual sample count. Cuts favour pauses. If speech is
continuous, words near a cut can be missed or repeated. Check these passages carefully. One
download may use at most 1.5 GB, and needs the free space set in Settings plus about 2 MB per
minute of video.

### Pause, cancel, skip

- **Pause**: no new step is scheduled and no new request is sent to YouTube; a video waiting for
  its turn goes back to the queue. A request already sent, and a transcription already running,
  finish, then those videos wait. At most six temporary audio files are kept; beyond that a paused
  video's audio is deleted and downloaded again after Resume.
- **Cancel** (video or batch): running work stops at the next checkpoint and temporary audio is
  deleted. A metadata or caption request already sent finishes, and its result is discarded.
- **Restart or crash**: unfinished videos return to the queue; finished ones are kept.

## Whisper profiles and models

| Profile | Default model | Download |
|---|---|---|
| Fast | base | about 145 MB |
| Balanced | small | about 485 MB |
| High accuracy | large-v3 | about 3.1 GB |

Models are downloaded only after you confirm, and are kept in the Hugging Face cache
(`%USERPROFILE%\.cache\huggingface`). Models are changeable in **Settings**. A model is used only
when all its files are present; an incomplete one offers **Repair**.

Automatic placement ran `base`, `small` and `medium` on the 2 GB MX350 in local tests.
Larger models are expected to need CPU on this card. Memory estimates vary by hardware.
Even a GPU preference uses a free-memory check. Unknown free memory means CPU.
After a GPU failure it can retry once on CPU and record the reason. A failed CPU retry ends the attempt.
Speed and accuracy depend on the hardware, the model and the recording; test with your own material.

## Export format

```
Title: Original video title
Source: https://www.youtube.com/watch?v=...
Language: en
Method: Original captions
Review status: Automated checks passed; accuracy is not guaranteed
Human verification: unchecked
Completeness: caption timing only; the text was not compared with the audio

TRANSCRIPT

...
```

Turning off descriptive headers removes the title, link and language. Every transcript TXT, transcript ZIP member
and clipboard copy keeps the method, automatic result, human check or unchecked status,
completeness limits, notes and warnings. A human check records your choice and never certifies
accuracy. Rejected attempts remain available for inspection. The separate source download
contains the raw input to cleanup. Timestamps are configurable. A ZIP lists what needs review or was left out in `review_warnings.txt`; you can
leave transcripts that need review out of it. A batch ZIP also contains `failed_urls.txt` (can be
imported again) and `batch_report.json`. File names are cleaned for Windows; videos with the same
title get their video ID added.

## Privacy

- No telemetry, analytics or uploads of transcripts.
- Network requests go to YouTube (captions, metadata, audio), `i.ytimg.com` (thumbnails shown in
  the table), Hugging Face (only when you download a model), and PyPI/npm during setup and update.
- Requests from other web sites or other machines are refused. The local server has no password:
  any program on this computer can use it while it runs, including one under another Windows account
  that is signed in. Do not run it on a computer you share with people you do not trust.
- Addresses of captions are checked where they connect, redirects included (see
  `docs/ARCHITECTURE.md` for the limits). Models come only from huggingface.co.

## Data

Everything is in `data\`: `transcriball.db` (batches, transcripts, settings), `logs\`, and `temp\`
(audio, emptied after use). Back up the entire data folder with the backend stopped, including any SQLite sidecars. Set
`TRANSCRIBALL_DATA` to use another folder.

**Removing** a transcript takes it out of the library; batches that used it keep their copy until
they are deleted, unless you choose to erase it there too.

**Upgrading** a database from an earlier version first saves `transcriball.db.v1.bak` or
`.v2.bak` (named for the old version). Transcripts from the first version are marked *Needs review*.
Older audio transcripts are not reused automatically, because the settings they were made with were
not all recorded. The backup keeps its own copy of every transcript until you delete that file.
The upgrade stops if the backup fails validation. See [restore instructions](docs/RECOVERY.md).
Cache policy 4 keeps older versions available for review but excludes them from automatic reuse.

## Known limitations

This is a release candidate. In particular:

- `setup.bat` and `update.bat` have been exercised with stand-in programs only, not on a clean
  Windows computer. Windows 10 and other graphics cards have not been tried.
- Downloading from YouTube has been checked with very little material, and YouTube changes often.
- Recordings over two hours, the `large-v3` and `large-v3-turbo` models, languages other than French
  and English, and speech over real music have not been measured.
- A real full disk, GPU out-of-memory error or native CUDA crash has not been reproduced.
- Saving to network shares is not supported. Removable drives have not been tried.
- Screen readers and browsers other than Chromium-based ones have not been tested.
- The server has no password (see [Privacy](#privacy)).
- Stopping the backend waits while the Windows folder picker is open.

## Development

```powershell
.venv\Scripts\python.exe -m pip install -r backend\requirements-dev.txt
```

```powershell
cd backend; ..\.venv\Scripts\python.exe -m pytest
```

```powershell
cd frontend; npm run dev
```

To build the source snapshot and release ZIP from the committed code (Git repository only):

```powershell
.venv\Scripts\python.exe tools\build_release.py
```

`npm run dev` serves the interface on port 5173 and forwards `/api` to a running backend.
See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) and [docs/RECOVERY.md](docs/RECOVERY.md).

## Troubleshooting

| Symptom | What to check |
|---|---|
| Setup stops | Check Python, Node and FFmpeg in a new terminal. Review the console message. Leave Defender and organizational protections enabled. |
| No browser opens | Keep the launcher running and enter its printed loopback address. Check Diagnostics for missing dependencies. |
| Captions stop working | Run `update.bat`. Respect rate limits and access restrictions. |
| Model unavailable | Open Advanced Settings to confirm download or repair. Try CPU and a smaller model if GPU memory is limited. |
| ZIP cannot be saved | Choose an existing writable local folder with space for the ZIP plus 10 MB, or use browser download. |

## Contribute

[Report a problem or propose a feature](https://github.com/maxime35510/TranscribAll/issues), read the [contribution guide](CONTRIBUTING.md) or [report a security concern privately](SECURITY.md). Use synthetic examples only.

## License

[MIT](LICENSE) © 2027 maxime35510. Dependencies retain their own licenses. See [third-party notices](THIRD_PARTY_NOTICES.md).
