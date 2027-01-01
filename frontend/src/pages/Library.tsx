import { Copy, Download, Eye, RefreshCw, Trash2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { copyTranscript, downloadUrl, TranscriptDialog } from "../components/TranscriptDialog";
import { Badge, Button, Card, Check, Empty, Input, LoadError, PageHeader, Pager, Select, useFeedback } from "../components/ui";
import { api, type Batch, type TranscriptRow } from "../lib/api";
import { clock, date, METHODS, methodLabel } from "../lib/format";
import { useData, useDebounced } from "../lib/hooks";

const PAGE_SIZE = 25;
const EMPTY = { language: "", method: "", batch_id: "", date_from: "", date_to: "" };

export default function Library() {
  const [search, setSearch] = useState("");
  const [filters, setFilters] = useState(EMPTY);
  const [warnings, setWarnings] = useState(false);
  const [page, setPage] = useState(1);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [preview, setPreview] = useState<number | null>(null);
  const term = useDebounced(search, 300);
  const { attempt, confirm, toast } = useFeedback();
  const navigate = useNavigate();
  const [includeReview, setIncludeReview] = useState(true);
  const everywhere = useRef(false);

  const query = new URLSearchParams({ search: term, page: String(page), page_size: String(PAGE_SIZE) });
  if (filters.language) query.set("language", filters.language);
  if (filters.method) query.set("method", filters.method);
  if (filters.batch_id) query.set("batch_id", filters.batch_id);
  if (warnings) query.set("warnings", "true");
  if (filters.date_from) query.set("date_from", String(new Date(`${filters.date_from}T00:00`).getTime() / 1000));
  if (filters.date_to) query.set("date_to", String(new Date(`${filters.date_to}T00:00`).getTime() / 1000 + 86400));

  const { data, error, reload } = useData(
    () => api.get<{ total: number; transcripts: TranscriptRow[]; languages: string[] }>(`/transcripts?${query}`), String(query));
  const batches = useData(() => api.get<{ batches: Batch[] }>("/batches?page_size=100"), "batches");
  useEffect(() => setPage(1), [term, filters, warnings]);

  const set = (key: keyof typeof EMPTY, value: string) => setFilters({ ...filters, [key]: value });
  const rows = data?.transcripts ?? [];
  const allChosen = rows.length > 0 && rows.every((r) => selected.has(r.id));
  const toggle = (ids: number[], on: boolean) => {
    const next = new Set(selected);
    ids.forEach((id) => (on ? next.add(id) : next.delete(id)));
    setSelected(next);
  };

  async function remove(row: TranscriptRow) {
    everywhere.current = false;
    if (await confirm({
      title: "Remove this transcript?", action: "Remove", danger: true,
      body: (
        <>
          <p className="mb-3" dir="auto">"{row.title}" will leave the library and will not be reused. Batches that already
            used it keep their copy until you delete them.</p>
          <Check label="Erase it from those batches too" hint="Their videos will be shown as failed. This cannot be undone."
            onChange={(e) => (everywhere.current = e.target.checked)} />
        </>
      ),
    })) await attempt(async () => {
      await api.del(`/transcripts/${row.id}${everywhere.current ? "?permanent=true" : ""}`);
      toggle([row.id], false);
      await reload();
    }, "Transcript removed");
  }

  async function redo(row: TranscriptRow) {
    const audio = row.method === "whisper";
    if (await confirm({
      title: "Transcribe this video again?", action: "Start",
      body: audio ? "A new batch is created that ignores the cache and transcribes the audio. Confirm only if you are authorised to access it."
        : "A new batch is created that ignores the cache and fetches the captions again.",
    })) await attempt(async () => {
      const batch = await api.post<Batch>("/batches", {
        name: `Again: ${row.title ?? row.video_id}`.slice(0, 200), text: row.url,
        options: { force_fresh: true, force_audio: audio, audio_authorized: audio },
      });
      navigate(`/batches/${batch.id}`);
    });
  }

  return (
    <>
      <PageHeader title="Transcript library" subtitle="Stored on this computer and reused automatically">
        <Check label="Include transcripts that need review" checked={includeReview}
          onChange={(e) => setIncludeReview(e.target.checked)} />
        <Button variant="primary" disabled={!selected.size}
          onClick={() => attempt(() => api.saveFile("/transcripts/export",
            { ids: [...selected], include_review: includeReview }, "transcripts.zip"))}>
          <Download size={15} /> Export selected{selected.size ? ` (${selected.size})` : ""}
        </Button>
      </PageHeader>
      {error && <LoadError error={error} retry={reload} />}
      <Card>
        <div className="flex flex-wrap items-center gap-2 border-b border-line p-3">
          <Input className="min-w-60 flex-1" type="search" placeholder="Search titles and text" aria-label="Search transcripts"
            value={search} onChange={(e) => setSearch(e.target.value)} />
          <Select aria-label="Language" value={filters.language} onChange={(e) => set("language", e.target.value)}>
            <option value="">All languages</option>
            {data?.languages.map((l) => <option key={l} value={l}>{l}</option>)}
          </Select>
          <Select aria-label="Method" value={filters.method} onChange={(e) => set("method", e.target.value)}>
            <option value="">All methods</option>
            {Object.entries(METHODS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
          </Select>
          <Select aria-label="Batch" className="max-w-48" value={filters.batch_id} onChange={(e) => set("batch_id", e.target.value)}>
            <option value="">All batches</option>
            {batches.data?.batches.map((b) => <option key={b.id} value={b.id}>{b.name}</option>)}
          </Select>
          <label className="flex items-center gap-1 text-xs text-muted">From
            <Input type="date" value={filters.date_from} onChange={(e) => set("date_from", e.target.value)} />
          </label>
          <label className="flex items-center gap-1 text-xs text-muted">To
            <Input type="date" value={filters.date_to} onChange={(e) => set("date_to", e.target.value)} />
          </label>
          <Check label="Needs review" checked={warnings} onChange={(e) => setWarnings(e.target.checked)} />
        </div>
        {rows.length > 0 && (
          <div className="border-b border-line px-4 py-2">
            <Check label="Select all on this page" checked={allChosen}
              onChange={(e) => toggle(rows.map((r) => r.id), e.target.checked)} />
          </div>
        )}
        {data && rows.length === 0 && <Empty>No transcripts match.</Empty>}
        {rows.map((row) => (
          <article key={row.id} className="flex gap-3 border-b border-line px-4 py-3">
            <input type="checkbox" className="mt-1 size-4 shrink-0" aria-label={`Select ${row.title}`}
              checked={selected.has(row.id)} onChange={(e) => toggle([row.id], e.target.checked)} />
            <div className="min-w-0 flex-1">
              <h2 className="font-semibold break-words" dir="auto">{row.title}</h2>
              <div className="my-1 flex flex-wrap gap-1.5">
                <Badge>{methodLabel(row.method, row.provenance)}{row.model ? ` · ${row.model}` : ""}</Badge>
                <Badge>{row.language ?? "unknown"}</Badge>
                <Badge>{clock(row.duration)}</Badge>
                <Badge>{date(row.created_at)}</Badge>
                {row.quality === "needs_review" && <Badge tone="warn">Needs review</Badge>}
                {row.verified_at && <Badge tone="ok">Checked by you</Badge>}
              </div>
              <p className="line-clamp-2 text-muted" dir="auto">{row.excerpt}</p>
              <div className="mt-2 flex flex-wrap gap-1">
                <Button small onClick={() => setPreview(row.id)}><Eye size={13} /> Preview</Button>
                <Button small onClick={() => attempt(() => copyTranscript(row.id).then(() => toast("Transcript copied")))}><Copy size={13} /> Copy</Button>
                <a className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2 py-1 text-xs font-medium hover:bg-surface-2"
                  href={downloadUrl(row.id)} download><Download size={13} /> TXT</a>
                <Button small onClick={() => redo(row)}><RefreshCw size={13} /> Transcribe again</Button>
                <Button small variant="danger" onClick={() => remove(row)}><Trash2 size={13} /> Remove</Button>
              </div>
            </div>
          </article>
        ))}
        {data && <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}
      </Card>
      {preview !== null && <TranscriptDialog id={preview} onClose={() => setPreview(null)} />}
    </>
  );
}
