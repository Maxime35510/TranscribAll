import { useRef, useState } from "react";
import { AudioLines, UploadCloud, Download, FileArchive, Cpu, Trash2 } from "lucide-react";
import { cacheName } from "../model.js";
import { archive, decode, recognize, languageName, describe } from "../engine.js";
import { CopyButton, download } from "./shared";

type Run = { abort: AbortController; worker?: Worker };
type Draft = { text: string; language: string; device: string; remarks: string[] };
type Entry = { name: string; state: string; draft?: Draft };
type Step = { message: string; value?: number };
const filename = (i: number) => "Transcript-" + String(i + 1).padStart(2, "0") + ".txt";
function format(name: string, draft: Draft) {
  const header = [
    "Experimental browser draft (Whisper Base). Needs review.",
    "Source: " + name,
    "Language: " + draft.language,
  ];
  return [header.join("\n"), draft.remarks.join("\n"), draft.text]
    .filter(Boolean)
    .join("\n\n")
    .replace(/\r?\n/g, "\r\n");
}
export function Media() {
  const [files, setFiles] = useState<File[]>([]);
  const [entries, setEntries] = useState<Entry[]>([]);
  const [cache, setCache] = useState("");
  const [step, setStep] = useState<Step>({ message: "" });
  const [consent, setConsent] = useState(false);
  const [language, setLanguage] = useState("auto");
  const [device, setDevice] = useState("cpu");
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState(false);
  const active = useRef<Run | null>(null);
  function report(message: string, value?: number) {
    setStep({ message, value });
  }
  function select(list: FileList) {
    if (active.current) return;
    const chosen = Array.from(list);
    const error =
      chosen.length > 4
        ? "Select no more than four files."
        : chosen.some((f) => !f.size || f.size > 25000000)
          ? "Choose nonempty files up to 25 MB each."
          : "";
    setFiles(error ? [] : chosen);
    setConsent(false);
    report(error);
  }
  function patch(i: number, changes: Partial<Entry>) {
    setEntries((old) => old.map((entry, j) => (i === j ? { ...entry, ...changes } : entry)));
  }
  function finish(message: string) {
    active.current?.abort.abort();
    active.current?.worker?.terminate();
    active.current = null;
    setBusy(false);
    report(message);
    setEntries((old) =>
      old.map((e) =>
        ["Processing…", "Queued", "Decoding…"].includes(e.state) ? { ...e, state: "Stopped" } : e,
      ),
    );
  }
  async function start() {
    if (active.current || !consent || !files.length) return;
    if (
      !window.isSecureContext ||
      !window.Worker ||
      !window.WebAssembly ||
      !window.OfflineAudioContext ||
      !crypto.subtle
    )
      return report("This browser lacks secure worker or audio support. Try a current desktop browser.");
    if ("deviceMemory" in navigator && Number(navigator.deviceMemory) < 2)
      return report("Insufficient memory. Try a desktop browser.");
    const run: Run = { abort: new AbortController() };
    active.current = run;
    setBusy(true);
    setCache("");
    const offset = entries.length;
    setEntries((old) =>
      old.concat(
        files.map((f) => ({ name: f.name.replace(/[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/gu, " "), state: "Queued" })),
      ),
    );
    let count = 0;
    for (const [index, file] of files.entries()) {
      const i = index + offset;
      try {
        patch(i, { state: "Decoding…" });
        report("Opening file " + (index + 1) + " of " + files.length);
        const pcm = await decode(file, run.abort.signal);
        if (active.current !== run) return;
        patch(i, { state: "Processing…" });
        report("Loading recognition worker…");
        const result = (await recognize(run, pcm, language, device, report, setCache)) as {
          text: string;
          device: string;
          languages: string[];
          notes: Parameters<typeof describe>[0][];
        };
        if (active.current !== run) return;
        if (!result.text.trim()) throw Error("No speech recognized. Check the audio track.");
        count++;
        patch(i, {
          state: "Needs review",
          draft: {
            text: result.text,
            language: result.languages.map(languageName).join(", "),
            device: result.device === "webgpu" ? "WebGPU" : "CPU",
            remarks: result.notes.map(describe),
          },
        });
      } catch (e) {
        if (active.current !== run) return;
        patch(i, {
          state:
            e instanceof DOMException ? "Could not decode this audio. Try WAV or MP3." : (e as Error).message,
        });
      }
    }
    finish(
      count
        ? "Finished · " +
            count +
            (count === 1 ? " draft" : " drafts") +
            (files.length > count ? " · " + (files.length - count) + " without text" : "")
        : "No transcript was made. See the reason beside each file.",
    );
  }
  const outputs = () =>
    entries.flatMap(({ draft, name }, i) => (draft?.text.trim() ? [[filename(i), format(name, draft)]] : []));
  return (
    <>
      <div className="split">
        <section className="panel">
          <div className="flex items-center flex-wrap justify-between gap-2">
            <h2>Audio &amp; video</h2>
            <small>Experimental</small>
          </div>
          <label
            className={"drop " + (drag ? "over" : "")}
            onDragOver={(e) => {
              e.preventDefault();
              if (!busy) setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              select(e.dataTransfer.files);
            }}
          >
            <input
              className="sr-only"
              disabled={busy}
              id="media"
              type="file"
              multiple
              accept="audio/*,video/*"
              onChange={(e) => {
                if (e.target.files) select(e.target.files);
                e.target.value = "";
              }}
            />
            <UploadCloud size={32} />
            {files.length ? (
              files.map((file, i) => <b key={i}>{file.name}</b>)
            ) : (
              <b>
                Drop files here or <span>browse</span>
              </b>
            )}
            <span className="fine">
              {files.length
                ? "Choose again to replace selection"
                : "Up to 4 files · 25 MB and 3 minutes each"}
            </span>
          </label>
          <p className="fine">Try WAV or MP3. Video requires a browser-decodable audio track.</p>
          <div className="grid sm:grid-cols-2 gap-4">
            <label>
              Speech language
              <select
                id="lang"
                disabled={busy}
                value={language}
                onChange={(e) => setLanguage(e.target.value)}
              >
                <option value="auto">Detect automatically</option>
                <option value="en">English</option>
                <option value="fr">French</option>
              </select>
            </label>
            <label>
              Processing
              <select id="device" disabled={busy} value={device} onChange={(e) => setDevice(e.target.value)}>
                <option value="cpu">CPU (recommended)</option>
                <option value="webgpu">WebGPU if available</option>
              </select>
            </label>
          </div>
        </section>
        <section className="panel">
          <h2>
            <Cpu />
            Local recognition
          </h2>
          <p>
            Whisper Base runs in this browser. First use downloads about 110 MB including an 80 MB model from
            Hugging Face, verified and cached locally.
          </p>
          <label className="flex items-start gap-3 my-5">
            <input
              type="checkbox"
              id="consent"
              disabled={busy || !files.length}
              checked={consent}
              onChange={(e) => setConsent(e.target.checked)}
            />
            I have permission to transcribe these files and agree to download the model if needed.
          </label>
          <div className="flex flex-wrap items-center gap-3">
            <button
              id="start"
              className="btn primary"
              disabled={!consent || busy || !files.length}
              onClick={start}
            >
              <AudioLines />
              Transcribe locally
            </button>
            <button
              className="btn"
              id="cancel"
              disabled={!busy}
              onClick={() => finish("Cancelled. Completed drafts are still available.")}
            >
              Cancel
            </button>
          </div>
          {busy && (
            <progress id="progress" max={1} value={step.value ?? undefined} aria-label="Current step" />
          )}
          <div role="status" id="status">
            {step.message}
          </div>
          <button
            className="link inline-flex gap-2 items-center mt-4"
            id="clear"
            disabled={busy}
            onClick={async () => {
              try {
                await caches.delete(cacheName);
                setCache("Model removed from this browser’s cache.");
              } catch {
                setCache("Cache unavailable. Clear site storage in your browser.");
              }
            }}
          >
            <Trash2 size={15} />
            Clear cached model
          </button>
          <div id="cache" role="status">
            {cache}
          </div>
        </section>
      </div>
      {entries.length > 0 && (
        <section id="results" className="panel mt-5">
          <div className="flex items-center flex-wrap gap-3 justify-between">
            <h2>Draft transcripts</h2>
            <button
              id="zip"
              disabled={!entries.some((e) => e.draft?.text.trim())}
              className="btn"
              onClick={() => download(archive(outputs()), "TranscribAll-drafts.zip")}
            >
              <FileArchive />
              Download ZIP
            </button>
          </div>
          <p className="fine">
            ZIP includes every nonempty draft below, including earlier runs. Reload to clear this workspace.
          </p>
          <div id="items">
            {entries.map(({ name, state, draft }, i) => (
              <div className="entry" key={i}>
                <strong>{name}</strong>
                <div role="status">
                  {state}
                  {draft && " · " + draft.language + " · " + draft.device}
                </div>
                {draft && (
                  <>
                    {draft.remarks.map((note, index) => (
                      <div key={index} className="warn">
                        {note}
                      </div>
                    ))}
                    <textarea
                      rows={5}
                      aria-label={"Edit transcript " + (i + 1)}
                      spellCheck={false}
                      value={draft.text}
                      onChange={(e) => patch(i, { draft: { ...draft, text: e.target.value } })}
                    />
                    <div className="flex gap-3 flex-wrap">
                      <button
                        className="btn"
                        disabled={!draft.text.trim()}
                        onClick={() =>
                          download(new Blob([format(name, draft)], { type: "text/plain" }), filename(i))
                        }
                      >
                        <Download />
                        Download TXT
                      </button>
                      <CopyButton label="Copy text" value={draft.text} />
                    </div>
                  </>
                )}
              </div>
            ))}
          </div>
        </section>
      )}
      <p className="fine mt-5">
        Review every draft. In tests on clearly read speech, word error was about 10% in English and 30% in
        French. Noise and conversation can make it worse. Download edits before reloading.
      </p>
    </>
  );
}
