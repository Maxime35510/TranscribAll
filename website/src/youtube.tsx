import { useRef, useState, useMemo } from "react";
import { Upload, Download, Monitor, ArrowRight } from "lucide-react";
import { checkLinks, linksFromCsv } from "../links.js";
import { CopyButton, download } from "./shared";

const quality = { fast: "Fast", balanced: "Balanced", high: "High accuracy" };
export function YouTube() {
  const [input, setInput] = useState("");
  const [error, setError] = useState("");
  const [mode, setMode] = useState<keyof typeof quality>("balanced");
  const revision = useRef(0);
  const { ids, invalid, duplicates } = useMemo(() => checkLinks(input), [input]);
  const clean = ids.map((id) => "https://www.youtube.com/watch?v=" + id).join("\r\n");
  function change(value: string) {
    revision.current++;
    setError("");
    setInput(value);
  }
  async function importFile(file: File) {
    const ticket = ++revision.current;
    try {
      if (!/\.(txt|csv)$/i.test(file.name) || file.size > 100000)
        throw Error("Choose a UTF-8 TXT or CSV up to 100 KB.");
      const text = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
      if (ticket !== revision.current) return;
      const value = [input, text && /\.csv$/i.test(file.name) ? linksFromCsv(text) : text]
        .filter(Boolean)
        .join("\n");
      if (value.length > 100000) throw Error("Combined list is too long. Split it into smaller batches.");
      change(value);
    } catch (e) {
      if (ticket === revision.current)
        setError(
          e instanceof TypeError ? "Could not read UTF-8. Check the file encoding." : (e as Error).message,
        );
    }
  }
  return (
    <div className="split">
      <section className="panel">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2>YouTube batch</h2>
          <small>Windows required</small>
        </div>
        <p>Check links here. Only the Windows app can retrieve captions and transcribe YouTube audio.</p>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <label htmlFor="urls">Videos and Shorts</label>
          <label className="pick inline-flex gap-2 items-center">
            <Upload size={16} />
            Import TXT or CSV
            <input
              className="sr-only"
              type="file"
              id="file"
              accept=".csv,.txt"
              onChange={(e) => {
                const file = e.target.files?.[0];
                e.target.value = "";
                if (file) void importFile(file);
              }}
            />
          </label>
        </div>
        <textarea
          rows={5}
          id="urls"
          value={input}
          autoComplete="off"
          spellCheck={false}
          maxLength={100000}
          placeholder="Paste one YouTube link per line"
          onChange={(e) => change(e.target.value)}
        />
        {error && <p role="alert">{error}</p>}
        <div className="flex justify-between gap-3 items-start">
          <div id="check" role="status">
            {ids.length} unique · {duplicates} duplicates · {invalid.length} invalid
            {invalid.length > 0 && (
              <div className="warn">
                Skipped on lines {[...new Set(invalid)].slice(0, 10).join(", ")}
                {invalid.length > 10 ? "…" : ""}
              </div>
            )}
          </div>
          {input && (
            <button className="link" onClick={() => change("")}>
              Clear
            </button>
          )}
        </div>
        <div className="flex flex-wrap gap-3 mt-5">
          <CopyButton value={clean} label="Copy links for Windows" primary />
          <button
            id="saveLinks"
            disabled={!clean}
            className="btn"
            onClick={() => download(new Blob([clean], { type: "text/plain" }), "TranscribAll-links-only.txt")}
          >
            <Download />
            Save links only (.txt)
          </button>
        </div>
        <p className="fine">Only unique links are transferred. No transcript is created here.</p>
      </section>
      <section className="panel">
        <h2>
          <Monitor />
          Continue on Windows
        </h2>
        <p>rc.2 can’t open a batch automatically. Choose the same quality in the app.</p>
        <label>
          Preferred audio quality
          <select id="quality" value={mode} onChange={(e) => setMode(e.target.value as keyof typeof quality)}>
            {Object.entries(quality).map(([key, v]) => (
              <option key={key} value={key}>
                {v}
              </option>
            ))}
          </select>
        </label>
        <ol id="handoff">
          <li>
            Run <b>start.bat</b> in TranscribAll.
          </li>
          <li>
            Open <b>New batch</b>. Paste the copied links or import the saved TXT.
          </li>
          <li>
            Choose <b>{quality[mode]}</b> and <b>Start transcribing</b>. Captions come first. Authorize audio
            only with permission.
          </li>
        </ol>
        <a className="link inline-flex items-center gap-2" href="#downloads">
          Get the Windows app <ArrowRight size={16} />
        </a>
      </section>
    </div>
  );
}
