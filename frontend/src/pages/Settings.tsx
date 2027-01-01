import { ExportFolder } from "../components/ExportFolder";
import { Download } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { Badge, Button, Card, Check, Input, LoadError, PageHeader, Select, useFeedback } from "../components/ui";
import { api, type Model, type Settings } from "../lib/api";
import { LANGUAGES } from "../lib/format";
import { useData } from "../lib/hooks";
import { useTheme, type Theme } from "../lib/theme";

const size = (mb: number) => (mb >= 1000 ? `${(mb / 1000).toFixed(1)} GB` : `${mb} MB`);

const Field = ({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) => (
  <label className="block">
    <span className="mb-1 block font-medium">{label}</span>
    {children}
    {hint && <span className="mt-1 block text-xs text-muted">{hint}</span>}
  </label>
);

const Section = ({ title, children }: { title: string; children: ReactNode }) => (
  <Card>
    <h2 className="border-b border-line px-4 py-3 font-semibold">{title}</h2>
    <div className="grid gap-4 p-4 sm:grid-cols-2">{children}</div>
  </Card>
);

export default function SettingsPage() {
  const stored = useData(() => api.get<Settings>("/settings"), "settings");
  const models = useData(() => api.get<{ models: Model[] }>("/models"), "models");
  const [draft, setDraft] = useState<Settings | null>(null);
  const [theme, setTheme] = useTheme();
  const { attempt, confirm } = useFeedback();

  // A reload after a reconnection must not throw away changes that have not been saved.
  const loaded = useRef<Settings | null>(null);
  useEffect(() => {
    if (!stored.data) return;
    const previous = JSON.stringify(loaded.current);
    loaded.current = stored.data;
    setDraft((current) => (current && JSON.stringify(current) !== previous ? current : stored.data));
  }, [stored.data]);
  const downloading = models.data?.models.some((m) => m.status === "downloading");
  useEffect(() => {
    if (!downloading) return;
    const timer = setInterval(models.reload, 2000);
    return () => clearInterval(timer);
  }, [downloading, models.reload]);

  if (!draft) {
    return <>{stored.error && <LoadError error={stored.error} retry={stored.reload} />}<PageHeader title="Settings" /></>;
  }

  const set = (patch: Partial<Settings>) => setDraft({ ...draft, ...patch });
  const dirty = JSON.stringify(draft) !== JSON.stringify(stored.data);
  const save = () => attempt(async () => {
    const saved = await api.put<Settings>("/settings", draft);
    stored.setData(saved);
    setDraft(saved);
  }, "Settings saved");

  const number = (key: keyof Settings, label: string, min: number, max: number, hint?: string) => (
    <Field label={label} hint={hint}>
      <Input className="w-full" type="number" min={min} max={max} value={draft[key] as number}
        onChange={(e) => set({ [key]: Number(e.target.value) })} />
    </Field>
  );
  const modelSelect = (key: "fast_model" | "balanced_model" | "high_model", label: string) => (
    <Field label={label}>
      <Select className="w-full" value={draft[key]} onChange={(e) => set({ [key]: e.target.value })}>
        {models.data?.models.map((m) => (
          <option key={m.name} value={m.name}>{m.name} · {size(m.size_mb)}{m.downloaded ? " · downloaded" : ""}</option>
        ))}
      </Select>
    </Field>
  );

  async function download(model: Model) {
    if (await confirm({
      title: `${model.incomplete ? "Repair" : "Download"} the ${model.name} model?`,
      action: model.incomplete ? "Repair" : "Download",
      body: model.incomplete
        ? `These files are missing or damaged: ${model.missing?.join(", ")}. They will be downloaded from Hugging Face.`
        : `About ${size(model.size_mb)} will be downloaded from Hugging Face and stored on this computer.`,
    })) await attempt(async () => {
      await api.post(`/models/${model.name}/download`, { confirm: true });
      await models.reload();
    }, "Download started");
  }

  return (
    <>
      <PageHeader title="Settings">
        <Button variant="primary" disabled={!dirty} onClick={save}>Save changes</Button>
      </PageHeader>
      <div className="max-w-4xl space-y-4">
        <Section title="Transcription">
          <Field label="Transcription quality">
            <Select className="w-full" value={draft.default_profile} onChange={(e) => set({ default_profile: e.target.value as Settings["default_profile"] })}>
              <option value="fast">Fast</option><option value="balanced">Balanced</option><option value="high">High accuracy</option>
            </Select>
          </Field>
          <Field label="Default language">
            <Select className="w-full" value={draft.default_language} onChange={(e) => set({ default_language: e.target.value })}>
              {LANGUAGES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
          </Field>
          <div className="sm:col-span-2">
            <Check label="Automatically use audio when captions are incomplete"
              hint="You must still authorise audio access for each batch."
              checked={draft.auto_audio_fallback} onChange={(e) => set({ auto_audio_fallback: e.target.checked })} />
          </div>
        </Section>
        <Section title="ZIP exports">
          <div className="space-y-4 sm:col-span-2">
            <ExportFolder label="Default export folder" value={draft.default_export_folder}
              onChange={(default_export_folder) => set({ default_export_folder })} />
            <Check label="Save a ZIP automatically when a batch finishes"
              hint={draft.default_export_folder ? "Applies to new batches. Existing files are kept." :
                "Choose a folder for automatic saves. Leave it blank for browser downloads."}
              checked={draft.auto_export} onChange={(e) => set({ auto_export: e.target.checked })} />
          </div>
        </Section>
        <details className="space-y-4">
          <summary className="cursor-pointer rounded-lg border border-line bg-surface p-4 font-semibold">Advanced Settings</summary>
          <Section title="Whisper and audio processing">
            {modelSelect("fast_model", "Fast model")}
            {modelSelect("balanced_model", "Balanced model")}
            {modelSelect("high_model", "High accuracy model")}
            <Field label="Processing device" hint="Automatic picks the GPU only when the model fits in its memory.">
              <Select className="w-full" value={draft.device} onChange={(e) => set({ device: e.target.value as Settings["device"] })}>
                <option value="auto">Automatic</option><option value="cpu">CPU only</option><option value="cuda">NVIDIA GPU</option>
              </Select>
            </Field>
            <Field label="Audio volume" hint="Evening out helps quiet speakers but can also raise other voices and music. Can be changed per retry.">
              <Select className="w-full" value={draft.audio_preprocessing}
                onChange={(e) => set({ audio_preprocessing: e.target.value as Settings["audio_preprocessing"] })}>
                <option value="level">Even out quiet voices</option><option value="none">Original audio</option>
              </Select>
            </Field>
            <Check label="Voice activity detection" hint="Skips silence, which reduces invented text."
              checked={draft.vad_filter} onChange={(e) => set({ vad_filter: e.target.checked })} />
          </Section>

          <Card>
            <h2 className="border-b border-line px-4 py-3 font-semibold">Whisper models</h2>
            {models.data?.models.map((m) => (
              <div key={m.name} className="flex flex-wrap items-center gap-3 border-b border-line px-4 py-2.5 last:border-0">
                <span className="w-32 font-medium">{m.name}</span>
                <span className="min-w-40 flex-1 text-muted">{m.note} · about {size(m.size_mb)}</span>
                {m.error && <span className="text-xs text-bad">{m.error}</span>}
                {m.downloaded ? <Badge tone="ok">Downloaded</Badge>
                  : m.status === "downloading" ? <Badge tone="accent">{m.downloaded_mb ?? 0} of ~{m.size_mb} MB</Badge>
                  : <>
                    {m.incomplete && <Badge tone="warn">Incomplete</Badge>}
                    <Button small onClick={() => download(m)}><Download size={13} /> {m.incomplete ? "Repair" : "Download"}</Button>
                  </>}
              </div>
            ))}
          </Card>

          <Section title="Queue and network">
            {number("metadata_workers", "Metadata workers", 1, 4)}
            {number("caption_workers", "Caption workers", 1, 4)}
            {number("download_workers", "Audio download workers", 1, 2, "Whisper always runs one video at a time.")}
            {number("max_retries", "Automatic retries", 0, 10, "Only for temporary failures.")}
            {number("retry_base_seconds", "First retry delay (seconds)", 0, 600, "Doubles after each attempt.")}
            {number("request_interval_seconds", "Delay between YouTube requests (seconds)", 0, 60)}
            {number("min_free_disk_mb", "Free disk space to keep for audio (MB)", 0, 1000000,
              "Checked before audio is downloaded. Saving a ZIP only needs room for the file.")}
            {number("max_audio_minutes", "Longest recording to transcribe (minutes)", 1, 720,
              "Videos with captions are not affected. Over 15 minutes the audio is processed in parts.")}
          </Section>

          <Section title="Export">
            <Check label="Include title, link and language in TXT files" checked={draft.include_headers} onChange={(e) => set({ include_headers: e.target.checked })} />
            <Check label="Timestamps in TXT files" checked={draft.include_timestamps} onChange={(e) => set({ include_timestamps: e.target.checked })} />
          </Section>

          <Section title="Appearance">
            <Field label="Theme">
              <Select className="w-full" value={theme} onChange={(e) => setTheme(e.target.value as Theme)}>
                <option value="system">Follow system</option><option value="light">Light</option><option value="dark">Dark</option>
              </Select>
            </Field>
          </Section>
        </details>
      </div>
    </>
  );
}
