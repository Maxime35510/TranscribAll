import { Download, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { Button, Card, Empty, LoadError, PageHeader, Pager, ProgressBar, StatusBadge, useFeedback } from "../components/ui";
import { api, type Batch } from "../lib/api";
import { date } from "../lib/format";
import { useData, useLive, useThrottle } from "../lib/hooks";
import { NewBatchLink } from "./Dashboard";

export default function History() {
  const [page, setPage] = useState(1);
  const { data, error, reload } = useData(
    () => api.get<{ total: number; batches: Batch[] }>(`/batches?page=${page}`), String(page));
  const refresh = useThrottle(reload, 1500);
  useLive(refresh);
  const { confirm, attempt } = useFeedback();

  async function remove(batch: Batch) {
    if (await confirm({
      title: `Delete "${batch.name}"?`, action: "Delete batch", danger: true,
      body: "The batch and its queue are removed. Transcripts stay in the library.",
    })) await attempt(async () => { await api.del(`/batches/${batch.id}`); await reload(); }, "Batch deleted");
  }

  return (
    <>
      <PageHeader title="Batch history"><NewBatchLink /></PageHeader>
      {error && <LoadError error={error} retry={reload} />}
      <Card>
        {data?.batches.length === 0 && <Empty>No batches yet.</Empty>}
        {data?.batches.map((b) => (
          <div key={b.id} className="flex flex-wrap items-center gap-4 border-b border-line px-4 py-3">
            <div className="min-w-48 flex-1">
              <Link className="font-semibold hover:underline" to={`/batches/${b.id}`}>{b.name}</Link>
              <div className="text-xs text-muted">
                {date(b.created_at)} · {b.stats.total} videos · {b.stats.completed} transcribed{b.stats.needs_review ? ` (${b.stats.needs_review} to review)` : ""} · {b.stats.failed} failed{b.stats.skipped ? ` · ${b.stats.skipped} skipped` : ""}{b.stats.cancelled ? ` · ${b.stats.cancelled} cancelled` : ""}
              </div>
              {b.status === "completed" && b.options.auto_export && (
                <div className="mt-1 text-xs">
                  {b.options.export_result?.error ? <span className="text-bad">ZIP save failed · Open batch for details</span>
                    : b.options.export_result?.path ? <span className="text-ok">ZIP saved</span> : "Saving ZIP…"}
                </div>
              )}
            </div>
            <div className="flex w-48 items-center gap-2">
              <ProgressBar value={b.stats.percent} label={`Progress of ${b.name}`} />
              <span className="w-10 text-right text-xs tabular-nums">{Math.floor(b.stats.percent)}%</span>
            </div>
            <StatusBadge batch status={b.status} />
            <div className="flex gap-1">
              {b.stats.completed > 0 && (
                <a className="inline-flex items-center gap-1 rounded-lg border border-line px-2 py-1 text-xs font-medium hover:bg-surface-2"
                  href={`/api/batches/${b.id}/export`} title="Download ZIP in browser" download><Download size={13} /> ZIP</a>
              )}
              <Button variant="ghost" small aria-label={`Delete ${b.name}`} title="Delete batch" onClick={() => remove(b)}><Trash2 size={14} /></Button>
            </div>
          </div>
        ))}
        {data && <Pager page={page} pageSize={20} total={data.total} onPage={setPage} />}
      </Card>
    </>
  );
}
