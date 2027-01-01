import { AlertTriangle, CheckCircle2, Info, RefreshCw, XCircle } from "lucide-react";
import { Button, Card, Empty, LoadError, PageHeader } from "../components/ui";
import { api } from "../lib/api";
import { useData } from "../lib/hooks";

type Check = { name: string; status: "ok" | "warning" | "error" | "info"; value: string; hint: string | null };
const ICONS = {
  ok: <CheckCircle2 size={18} className="text-ok" aria-label="OK" />,
  warning: <AlertTriangle size={18} className="text-warn" aria-label="Warning" />,
  error: <XCircle size={18} className="text-bad" aria-label="Problem" />,
  info: <Info size={18} className="text-muted" aria-label="Information" />,
};

export default function Diagnostics() {
  const { data, error, reload } = useData(() => api.get<{ checks: Check[] }>("/diagnostics"), "diagnostics");
  return (
    <>
      <PageHeader title="Diagnostics" subtitle="What TranscribAll found on this computer">
        <Button onClick={reload}><RefreshCw size={15} /> Check again</Button>
      </PageHeader>
      {error && <LoadError error={error} retry={reload} />}
      <Card className="max-w-4xl">
        {!data && !error && <Empty>Checking…</Empty>}
        {data?.checks.map((c) => (
          <div key={c.name} className="flex gap-3 border-b border-line px-4 py-3 last:border-0">
            <span className="mt-0.5 shrink-0">{ICONS[c.status]}</span>
            <div className="min-w-0">
              <div className="font-semibold">{c.name}</div>
              <div className="break-words text-muted">{c.value}</div>
              {c.hint && <div className="text-warn">{c.hint}</div>}
            </div>
          </div>
        ))}
      </Card>
    </>
  );
}
