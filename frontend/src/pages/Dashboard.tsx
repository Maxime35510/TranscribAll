import { Plus } from "lucide-react";
import { Link } from "react-router-dom";
import { BatchProgress, StatCards } from "../components/BatchProgress";
import { Card, Empty, LoadError, PageHeader, StatusBadge } from "../components/ui";
import { api, type Batch, type Stats } from "../lib/api";
import { date } from "../lib/format";
import { useData, useLive, useThrottle } from "../lib/hooks";

export const NewBatchLink = () => (
  <Link to="/new" className="inline-flex items-center gap-1.5 rounded-lg bg-accent px-3.5 py-2 font-medium text-accent-fg hover:opacity-90">
    <Plus size={16} /> New batch
  </Link>
);

export default function Dashboard() {
  const { data, error, reload } = useData(
    () => api.get<{ totals: Stats; active: Batch[]; recent: Batch[] }>("/overview"), "overview");
  const refresh = useThrottle(reload, 1000);
  useLive(refresh);

  return (
    <>
      <PageHeader title="Dashboard" subtitle="All batches on this computer"><NewBatchLink /></PageHeader>
      {error && <LoadError error={error} retry={reload} />}
      {data && (
        <div className="space-y-5">
          <StatCards stats={data.totals} />
          {data.active.map((batch) => (
            <BatchProgress key={batch.id} batch={batch}
              title={<Link className="truncate font-semibold hover:underline" to={`/batches/${batch.id}`}>{batch.name}</Link>} />
          ))}
          <Card>
            <h2 className="border-b border-line px-4 py-3 font-semibold">Recent batches</h2>
            {data.recent.length === 0 ? (
              <Empty>{data.active.length ? "Finished batches will appear here." : "No batches yet. Import a TXT or CSV file of YouTube links to start."}</Empty>
            ) : data.recent.map((b) => (
              <Link key={b.id} to={`/batches/${b.id}`} className="flex flex-wrap items-center justify-between gap-2 border-b border-line px-4 py-3 last:border-0 hover:bg-surface-2">
                <span className="font-medium">{b.name}</span>
                <span className="flex items-center gap-3 text-xs text-muted">
                  {b.stats.completed}/{b.stats.total} transcribed{b.stats.needs_review ? `, ${b.stats.needs_review} to review` : ""} · {date(b.created_at)} <StatusBadge batch status={b.status} />
                </span>
              </Link>
            ))}
          </Card>
        </div>
      )}
    </>
  );
}
