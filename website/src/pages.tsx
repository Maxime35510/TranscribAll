import { Download, ArrowUpRight, ListChecks, FileArchive, Captions } from "lucide-react";
import { docs, repo, zip, Profiles, Windows } from "./shared";

const credits = [
  ["yt-dlp", "https://github.com/yt-dlp/yt-dlp"],
  ["OpenAI Whisper", "https://github.com/openai/whisper"],
  ["Faster-Whisper", "https://github.com/SYSTRAN/faster-whisper"],
  ["CTranslate2", "https://github.com/OpenNMT/CTranslate2"],
  ["FFmpeg", "https://ffmpeg.org/"],
  ["Python", "https://www.python.org/"],
  ["FastAPI", "https://fastapi.tiangolo.com/"],
  ["React", "https://react.dev/"],
  ["SQLite", "https://sqlite.org/"],
  ["Transformers.js", "https://huggingface.co/docs/transformers.js/"],
  ["ONNX Runtime", "https://onnxruntime.ai/"],
  ["Whisper Base (Apache-2.0)", "https://huggingface.co/Xenova/whisper-base"],
  ["Runtime licenses", "runtime/transformers-license.txt"],
  ["ONNX license", "runtime/onnx-LICENSE.txt"],
  ["ONNX notices", "runtime/onnx-ThirdPartyNotices.txt"],
  ["UI licenses & Inter font", "licenses.txt"],
  ["Third-party notices", docs + "THIRD_PARTY_NOTICES.md"],
];
function Downloads() {
  return (
    <>
      <h1>Downloads</h1>
      <div className="split">
        <section className="panel">
          <div className="tile downloads">
            <Windows />
          </div>
          <h2>TranscribAll for Windows</h2>
          <p>v1.0.0-rc.2 · 518,902 bytes · Unsigned ZIP</p>
          <a className="btn primary" href={zip}>
            <Download />
            Download Windows ZIP
          </a>
          <p>
            Setup required. Clean installation and updates remain unverified. Stop if Windows blocks the
            package or the checksum differs.
          </p>
          <details>
            <summary>Verify SHA-256 before extracting</summary>
            <p>
              Run in PowerShell from your download folder and compare with the{" "}
              <a href={zip + ".sha256"}>published checksum</a>.
            </p>
            <code>Get-FileHash .\TranscribAll-1.0.0-rc.2.zip -Algorithm SHA256</code>
            <code>a9e1279547c7b9ff963602c1bb1a9b4ea8bd6934c5475af9cc7bb36bb2590979</code>
          </details>
          <a href={repo + "/releases"}>All releases ↗</a>
        </section>
        <section className="panel">
          <h2>Installation guide</h2>
          <p>
            Windows 10 or 11, Python 3.11+, Node.js LTS, FFmpeg and the{" "}
            <a href="https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist">
              Visual C++ runtime (x64)
            </a>
            . Setup needs internet and does not check for this runtime.
          </p>
          <ol>
            <li>Verify and extract the ZIP in a writable folder.</li>
            <li>
              Run <b>setup.bat</b> once. CPU works by default. CUDA is optional on compatible NVIDIA GPUs.
            </li>
            <li>
              Run <b>start.bat</b> and keep the window open. Your local workspace opens in your browser.
            </li>
          </ol>
          <a href={repo + "#install-start-update"}>Detailed instructions ↗</a>
        </section>
      </div>
    </>
  );
}
function About() {
  return (
    <>
      <h1>About TranscribAll</h1>
      <div className="split">
        <section className="panel">
          <h2>Made by Lou-Ming.</h2>
          <p>
            An independent open-source project focused on making transcription simpler and more accessible.
          </p>
          <Profiles />
          <p>
            <a href={repo}>Project repository</a> · <a href={docs + "CONTRIBUTING.md"}>Contributing</a> ·{" "}
            <a href={repo + "/issues"}>Issues</a>
          </p>
          <p>
            © 2027 maxime35510 · <a href={docs + "LICENSE"}>MIT License</a>
          </p>
        </section>
        <section id="privacy" tabIndex={-1} className="panel">
          <h2>Privacy policy</h2>
          <p>
            No uploads, accounts or analytics. Link checks run locally. GitHub Pages sees site requests and
            Hugging Face sees model requests after consent. Only theme and cached model assets persist here.
            Reload to discard inputs and drafts. Clear the model in Workspace.
          </p>
          <p>
            Clipboard, downloads and history may persist on your device. Windows contacts YouTube for video
            data and authorized audio. Other users on the same PC may reach the loopback service. Protect logs
            and exports and stop the server after use.
          </p>
          <a href={docs + "SECURITY.md"}>Security policy ↗</a>
        </section>
      </div>
      <section className="panel mt-5">
        <h2>Technology credits</h2>
        <div className="flex flex-wrap gap-x-5 gap-y-2">
          {credits.map(([label, url]) => (
            <a key={url} href={url}>
              {label}
            </a>
          ))}
        </div>
      </section>
    </>
  );
}
function Guide() {
  return (
    <>
      <h1>Documentation</h1>
      <div className="split">
        <section className="panel">
          <h2>Your first Windows batch</h2>
          <ol>
            <li>
              <a href="#downloads">Set up the app</a> and launch it with <b>start.bat</b>.
            </li>
            <li>
              Open <b>New batch</b>. Paste <a href="#youtube">prepared links</a> or import TXT or CSV.
            </li>
            <li>
              Choose Fast (Base, ~145 MB), Balanced (Small, ~485 MB) or High accuracy (Large-v3, ~3.1 GB).
              Confirm model downloads and audio only if authorized.
            </li>
            <li>
              Select <b>Start transcribing</b>. Check flagged passages, then export a ZIP.
            </li>
          </ol>
          <div className="flex flex-wrap gap-4">
            <a href={repo + "#readme"}>User guide ↗</a>
            <a href={docs + "docs/RECOVERY.md"}>Data recovery ↗</a>
            <a href={docs + "CHANGELOG.md"}>Changelog ↗</a>
          </div>
        </section>
        <a href="settings.png">
          <img src="settings.png" alt="Enlarge example Windows settings for quality, language and export" />
        </a>
      </div>
      <section className="panel mt-5" id="faq" tabIndex={-1}>
        <h2>Frequently asked questions</h2>
        <details>
          <summary>Can I transcribe YouTube here?</summary>
          <p>
            Embedding a video does not grant caption or audio access. This page checks links offline. The
            Windows app handles permitted videos, subject to availability and rate limits. For an authorized
            file on your device, try <a href="#media">browser transcription</a>.
          </p>
        </details>
        <details>
          <summary>How private is it?</summary>
          <p>
            Recognition runs locally. Read the <a href="#privacy">privacy policy</a> for network and storage
            details.
          </p>
        </details>
        <details>
          <summary>How accurate are drafts?</summary>
          <p>
            Compare with the recording. Even unflagged results can omit speech or invent words. Noise and
            overlapping speakers make recognition harder.
          </p>
        </details>
        <details>
          <summary>What if processing fails?</summary>
          <p>
            In the browser try WAV or MP3, CPU mode and a shorter clip. On Windows check prerequisites,
            launcher messages and Diagnostics. Run update.bat if YouTube changes. Respect access restrictions
            and leave Windows protections enabled.
          </p>
        </details>
        <details>
          <summary>How do I uninstall?</summary>
          <p>
            Stop the server. Back up data and exports before removing the extracted folder. External exports,
            shared model cache and prerequisites remain.
          </p>
        </details>
      </section>
    </>
  );
}
function Features() {
  return (
    <>
      <h1>Windows features</h1>
      <div className="split">
        <section className="panel">
          <h2>
            <ListChecks />
            Batch management
          </h2>
          <p>Import TXT, CSV or pasted URLs. Remove duplicates, pause, retry and resume individual videos.</p>
          <h2>
            <Captions />
            Captions and local Whisper
          </h2>
          <p>
            Try original-language captions first, then process authorized audio on CPU or NVIDIA GPU. Review
            warnings and compare transcript versions.
          </p>
          <h2>
            <FileArchive />
            Flexible exports
          </h2>
          <p>
            Save one TXT per usable transcript with a batch report. Download a ZIP during processing or save
            automatically to a folder.
          </p>
          <a className="btn primary" href="#downloads">
            Get the Windows app <ArrowUpRight />
          </a>
        </section>
        <figure>
          <a href="batch.png">
            <img src="batch.png" alt="Enlarge Windows batch screenshot with review counts and ZIP export" />
          </a>
          <figcaption>Windows app · Example data</figcaption>
        </figure>
      </div>
    </>
  );
}
export function Information({ page }: { page: string }) {
  return (
    <div className="wrap page info">
      {page === "downloads" ? (
        <Downloads />
      ) : page === "about" ? (
        <About />
      ) : page === "docs" ? (
        <Guide />
      ) : (
        <Features />
      )}
    </div>
  );
}
