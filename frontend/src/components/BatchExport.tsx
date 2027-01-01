import { Download, FolderOpen } from "lucide-react";
import { useState } from "react";
import { api, type Batch, type ExportResult } from "../lib/api";
import { ExportFolder } from "./ExportFolder";
import { Button, Card, Check, Dialog, Input, useFeedback } from "./ui";

export function BatchExport({ batch }: { batch: Batch }) {
  const { attempt } = useFeedback();
  const destination = batch.options.export_folder ?? "";
  const [folder, setFolder] = useState(destination);
  const [name, setName] = useState(batch.name);
  const [editing, setEditing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [includeReview, setReview] = useState(true);
  const [manual, setManual] = useState<ExportResult>();
  const auto = batch.status === "completed" && batch.options.auto_export;
  const result = auto ? batch.options.export_result : undefined;
  const output = manual?.folder || result?.folder || destination;
  const url = `/batches/${batch.id}/export`;

  async function save(target: string, filename: string) {
    setBusy(true);
    try {
      const saved = await api.post<ExportResult>(url + "/save", {
        folder: target, name: filename, include_review: includeReview,
      });
      setManual(saved);
      setEditing(false);
    } catch (error) {
      setManual({ error: (error as Error).message });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card className="space-y-3 p-4">
      <div className="flex flex-wrap items-center gap-2">
        {destination && !!batch.stats.completed && (
          <Button variant="primary" disabled={busy} onClick={() => save(destination, batch.name)}>
            <Download size={15} /> {busy ? "Saving…" : "Export ZIP"}
          </Button>
        )}
        {batch.stats.completed ? (
          <>
            <Button disabled={busy} onClick={() => { setEditing(true); setManual(undefined); }}>Save As…</Button>
            <a href={`/api${url}${includeReview ? "" : "?include_review=false"}`} download
              className={destination ? "px-2 text-accent hover:underline" :
                "order-first inline-flex items-center gap-1.5 rounded-lg bg-accent px-3.5 py-2 font-medium text-accent-fg hover:opacity-90"}>
              {destination ? "Browser download" : <><Download size={15} /> Export ZIP</>}
            </a>
          </>
        ) : <Button variant="primary" disabled><Download size={15} /> Export ZIP</Button>}
        {output && <Button variant="ghost" onClick={() => attempt(() => api.post("/exports/open", { folder: output }))}>
          <FolderOpen size={15} /> Open output folder
        </Button>}
        {!!batch.stats.needs_review && (
          <Check label="Include transcripts that need review" hint={batch.options.auto_export ? "Manual exports only. Automatic saves include these transcripts." : undefined} checked={includeReview}
            onChange={(e) => setReview(e.target.checked)} />
        )}
      </div>
      <div role="status" className="space-y-1 break-all text-sm">
        {destination && !result?.path && <p className="text-muted">
          {batch.options.auto_export && batch.status === "running" ? "Automatic ZIP when finished" : "ZIP folder"} · {destination}
        </p>}
        {auto && !result?.path && !result?.error && <p>Saving ZIP automatically…</p>}
        {result?.path && result.path !== manual?.path && (
          <p className="text-ok">{result.manual ? "ZIP saved" : "Automatically saved"} · {result.path}</p>
        )}
        {result?.error && !manual?.path && <p className="text-bad">Automatic export failed. {result.error}</p>}
        {manual?.path && <p className="text-ok">ZIP saved · {manual.path}</p>}
        {manual?.error && !editing && <p className="text-bad">{manual.error}</p>}
      </div>
      {editing && <Dialog title="Save As" onClose={() => setEditing(false)}>
        <div className="space-y-4">
          <label className="block">
            <span className="mb-1 block font-medium">ZIP name</span>
            <div className="flex items-center gap-2">
              <Input className="min-w-0 flex-1" value={name} maxLength={200} onChange={(e) => setName(e.target.value)} /> .zip
            </div>
          </label>
          <ExportFolder value={folder} onChange={setFolder} />
          <p className="text-xs text-muted">If the name is taken, a number is added to keep both files.</p>
          {manual?.error && <p role="alert" className="text-bad">{manual.error}</p>}
          <div className="flex justify-end gap-2">
            <Button onClick={() => setEditing(false)}>Cancel</Button>
            <Button variant="primary" disabled={busy || !folder || !name.trim()}
              onClick={() => save(folder, name.trim().replace(/\.zip$/i, ""))}>{busy ? "Saving…" : "Save ZIP"}</Button>
          </div>
        </div>
      </Dialog>}
    </Card>
  );
}
