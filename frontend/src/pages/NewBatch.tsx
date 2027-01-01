import { ExportFolder } from "../components/ExportFolder";
import { Download, FileText, Upload, X } from "lucide-react";
import { useEffect, useRef, useState, type DragEvent } from "react";
import { useNavigate } from "react-router-dom";
import { Badge, Button, Card, Check, ErrorNote, Input, LoadError, PageHeader, Select, useFeedback } from "../components/ui";
import { api, type Batch, type InvalidEntry, type Model, type Options, type Settings } from "../lib/api";
import { LANGUAGES } from "../lib/format";
import { useData, useDebounced } from "../lib/hooks";

type Parsed = { valid_count: number; invalid_count: number; duplicates: number; invalid: InvalidEntry[] };
const MAX_BYTES = 5_000_000;
const PROFILES = [
  { id: "fast", label: "Fast", hint: "Lightweight model, quickest" },
  { id: "balanced", label: "Balanced", hint: "Everyday accuracy and speed" },
  { id: "high", label: "High accuracy", hint: "Largest model, much slower" },
] as const;

/** Notepad can save UTF-16; decode by byte-order mark. */
async function readText(file: File) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  const encoding = bytes[0] === 0xff && bytes[1] === 0xfe ? "utf-16le"
    : bytes[0] === 0xfe && bytes[1] === 0xff ? "utf-16be" : "utf-8";
  return new TextDecoder(encoding).decode(bytes);
}

export default function NewBatch() {
  const navigate = useNavigate();
  const { toast, confirm, attempt } = useFeedback();
  const [customName, setName] = useState<string | null>(null);
  const [folder, setFolder] = useState("");
  const [auto, setAuto] = useState(false);
  const [text, setText] = useState("");
  const [file, setFile] = useState<string | null>(null);
  const [dragging, setDragging] = useState(false);
  const [parsed, setParsed] = useState<Parsed | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [options, setOptions] = useState<Options | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const name = customName ?? file?.replace(/\.(txt|csv)$/i, "").slice(0, 200) ?? "";
  const format = file?.toLowerCase().endsWith(".csv") ? "csv" : "txt";
  const settled = useDebounced(text, 350);

  const stored = useData(() => api.get<Settings>("/settings"), "settings");
  const settings = stored.data;
  const models = useData(() => api.get<{ models: Model[] }>("/models"), "models");

  useEffect(() => {
    if (settings && !options) {
      setFolder(settings.default_export_folder);
      setAuto(settings.auto_export);
      setOptions({
        profile: settings.default_profile, language: settings.default_language,
        force_audio: false, audio_authorized: false, force_fresh: false,
      });
    }
  }, [settings, options]);

  useEffect(() => {
    if (!settled.trim()) return setParsed(null);
    let current = true;
    api.post<Parsed>("/parse", { text: settled, format })
      .then((r) => current && (setParsed(r), setParseError(null)))
      .catch((e: Error) => current && (setParsed(null), setParseError(e.message)));
    return () => { current = false; };
  }, [settled, format]);

  const downloading = models.data?.models.some((m) => m.status === "downloading");
  useEffect(() => {
    if (!downloading) return;
    const timer = setInterval(models.reload, 2000);
    return () => clearInterval(timer);
  }, [downloading, models.reload]);

  async function load(files: FileList | null) {
    const chosen = files?.[0];
    if (!chosen) return;
    if (!/\.(txt|csv)$/i.test(chosen.name)) return toast("Choose a .txt or .csv file", true);
    if (chosen.size > MAX_BYTES) return toast("The file is larger than 5 MB", true);
    if (!customName) setName(null);
    setFile(chosen.name);
    setText(await readText(chosen));
  }

  const drop = (e: DragEvent) => {
    e.preventDefault();
    setDragging(false);
    void load(e.dataTransfer.files);
  };

  async function start() {
    setBusy(true);
    await attempt(async () => {
      const batch = await api.post<Batch & { warning: string | null }>("/batches",
        { name, text, format, options, export_folder: folder, auto_export: auto });
      if (batch.warning) toast(batch.warning, true);
      navigate(`/batches/${batch.id}`);
    });
    setBusy(false);
  }

  if (!options || !settings) {
    return (
      <>
        {stored.error && <LoadError error={stored.error} retry={stored.reload} />}
        <PageHeader title="New batch" subtitle={stored.error ? "Waiting for the server" : "Loading…"} />
      </>
    );
  }
  const set = (patch: Partial<Options>) => setOptions({ ...options, ...patch });
  const modelName = { fast: settings.fast_model, balanced: settings.balanced_model, high: settings.high_model };
  const selected = models.data?.models.find((m) => m.name === modelName[options.profile]);

  async function download(model: Model) {
    const ok = await confirm({
      title: `${model.incomplete ? "Repair" : "Download"} the ${model.name} model?`,
      body: `About ${model.size_mb >= 1000 ? `${(model.size_mb / 1000).toFixed(1)} GB` : `${model.size_mb} MB`} will be downloaded from Hugging Face and stored on this computer.`,
      action: model.incomplete ? "Repair" : "Download",
    });
    if (ok) await attempt(async () => {
      await api.post(`/models/${model.name}/download`, { confirm: true });
      await models.reload();
    }, "Download started");
  }

  return (
    <>
      <PageHeader title="New batch" subtitle="One YouTube video link per line. Duplicates are removed automatically." />
      <div className="grid grid-cols-[minmax(0,1fr)] gap-5 lg:grid-cols-[minmax(0,1fr)_22rem]">
        <Card className="min-w-0 p-4">
          <div onDragOver={(e) => { e.preventDefault(); setDragging(true); }} onDragLeave={() => setDragging(false)} onDrop={drop}
            className={`mb-3 flex flex-col items-center gap-2 rounded-lg border border-dashed p-5 text-center ${dragging ? "border-accent bg-surface-2" : "border-line"}`}>
            <Upload size={20} className="text-muted" />
            <p className="font-medium">Drop a TXT or CSV file here</p>
            <Button small onClick={() => picker.current?.click()}>Choose file</Button>
            <input ref={picker} type="file" accept=".txt,.csv" hidden
              onChange={(e) => { void load(e.target.files); e.target.value = ""; }} />
          </div>
          {file && (
            <div className="mb-2 flex items-center gap-2">
              <Badge><FileText size={12} /> {file}</Badge>
              <Button variant="ghost" small onClick={() => { setFile(null); setText(""); }}><X size={13} /> Clear</Button>
            </div>
          )}
          <label htmlFor="urls" className="mb-1 block font-medium">Links</label>
          <textarea id="urls" rows={8} value={text} spellCheck={false}
            onChange={(e) => setText(e.target.value)}
            onDragOver={(e) => e.preventDefault()} onDrop={drop}
            placeholder={"https://www.youtube.com/watch?v=…\nhttps://youtu.be/…\nhttps://www.youtube.com/shorts/…"}
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs whitespace-pre" />
          {parseError && <div className="mt-2"><ErrorNote>{parseError}</ErrorNote></div>}
          {parsed && (
            <div className="mt-2" aria-live="polite">
              <div className="flex flex-wrap gap-2">
                <Badge tone="ok">{parsed.valid_count} unique video{parsed.valid_count === 1 ? "" : "s"}</Badge>
                {parsed.duplicates > 0 && <Badge>{parsed.duplicates} duplicate{parsed.duplicates === 1 ? "" : "s"} removed</Badge>}
                {parsed.invalid_count > 0 && <Badge tone="bad">{parsed.invalid_count} invalid</Badge>}
              </div>
              {parsed.invalid.length > 0 && (
                <details className="mt-2">
                  <summary className="text-muted">Show invalid lines</summary>
                  <ul className="mt-1 max-h-48 overflow-auto rounded-lg bg-surface-2 p-3 text-xs">
                    {parsed.invalid.map((e, i) => <li key={i} className="break-all">Line {e.line}: {e.value} — {e.reason}</li>)}
                  </ul>
                </details>
              )}
            </div>
          )}
        </Card>

        <Card className="space-y-4 self-start p-4">
          <fieldset>
            <legend className="mb-1 font-medium">Transcription quality</legend>
            <div className="space-y-1.5">
              {PROFILES.map((p) => (
                <label key={p.id} className={`flex cursor-pointer items-center gap-3 rounded-lg border px-3 py-2 ${options.profile === p.id ? "border-accent" : "border-line"}`}>
                  <input type="radio" name="profile" checked={options.profile === p.id} onChange={() => set({ profile: p.id })} />
                  <span className="min-w-0 flex-1">
                    <span className="block font-medium">{p.label}</span>
                    <span className="block text-xs text-muted">{p.hint}</span>
                  </span>
                </label>
              ))}
            </div>
            <p className="mt-1.5 text-xs text-muted">Quality applies to audio only. Captions are used first.</p>
            {options.audio_authorized && selected && !selected.downloaded && (
              <div className="mt-2 flex flex-wrap items-center gap-2 text-warn">
                <span className="text-xs">
                  {selected.status === "downloading"
                    ? `Downloading ${selected.name}: ${selected.downloaded_mb ?? 0} of about ${selected.size_mb} MB`
                    : selected.incomplete ? `The ${selected.name} model is incomplete and needs repair.`
                      : `The ${selected.name} model is not downloaded.`}
                </span>
                {selected.status !== "downloading" && <Button small onClick={() => download(selected)}><Download size={13} /> {selected.incomplete ? "Repair" : "Download"}</Button>}
                {selected.error && <span className="text-xs text-bad">{selected.error}</span>}
              </div>
            )}
          </fieldset>
          <Check checked={options.audio_authorized}
            onChange={(e) => set({ audio_authorized: e.target.checked, force_audio: e.target.checked && options.force_audio })}
            label="I am authorised to access the audio"
            hint="Allow temporary audio when captions are unavailable. Audio is deleted afterwards." />
          <details className="space-y-4 border-t border-line pt-4">
            <summary className="cursor-pointer font-medium">Advanced batch options</summary>
            <label className="block">
              <span className="mb-1 block font-medium">Batch name</span>
              <Input className="w-full" maxLength={200} placeholder="Optional" value={name} onChange={(e) => setName(e.target.value)} />
            </label>
            <label className="block">
              <span className="mb-1 block font-medium">Spoken language</span>
              <Select className="w-full" value={options.language} onChange={(e) => set({ language: e.target.value })}>
                {LANGUAGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </Select>
              <span className="mt-1 block text-xs text-muted">Transcripts stay in the spoken language. Nothing is translated.</span>
            </label>
            <Check checked={options.force_audio} disabled={!options.audio_authorized}
              onChange={(e) => set({ force_audio: e.target.checked })}
              label="Force audio transcription" hint="Ignore captions and transcribe every video with Whisper." />
            <Check checked={options.force_fresh} onChange={(e) => set({ force_fresh: e.target.checked })}
              label="Force fresh transcription" hint="Do not reuse transcripts already in the library." />
            <ExportFolder value={folder} onChange={setFolder} />
            <Check label="Save ZIP automatically" checked={auto} onChange={(e) => setAuto(e.target.checked)}
              hint="Includes transcripts marked for review." />
          </details>
          <p className="break-all text-xs text-muted">
            {auto && !folder ? "Choose an export folder in Advanced batch options." :
              folder ? (auto ? "ZIP saves automatically to " : "ZIP folder · ") + folder : "Download the ZIP in your browser."}
          </p>
          <Button variant="primary" className="w-full" disabled={(auto && !folder) || busy || !parsed?.valid_count || settled !== text} onClick={start}>
            {parsed?.valid_count ? `Start transcribing ${parsed.valid_count}` : "Start transcribing"}
          </Button>
        </Card>
      </div>
    </>
  );
}
