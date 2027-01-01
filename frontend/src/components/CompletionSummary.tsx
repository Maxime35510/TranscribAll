import { AudioLines, CheckCircle2 } from "lucide-react";
import type { Batch } from "../lib/api";
import { human } from "../lib/format";
import { Button, Card } from "./ui";

/** Shown once a batch has stopped: what worked, what did not, and what to do next. */
export function CompletionSummary({ batch, onRetryAudio }: { batch: Batch; onRetryAudio: () => void }) {
  const { summary, stats } = batch;
  if (!summary || (batch.status !== "completed" && batch.status !== "cancelled")) return null;
  return (
    <Card className="p-4">
      <h2 className="flex items-center gap-2 font-semibold">
        <CheckCircle2 size={18} className={stats.failed || stats.needs_review ? "text-warn" : "text-ok"} />
        {batch.status === "cancelled" ? "Batch cancelled" : stats.failed ? "Batch finished with failures" : "Batch finished"}
      </h2>
      <p className="mt-1">
        {stats.completed.toLocaleString()} of {stats.total.toLocaleString()} videos transcribed in {human(stats.elapsed_seconds)}
        {stats.cached > 0 && `, ${stats.cached.toLocaleString()} reused from the library`}
        {stats.skipped + stats.cancelled > 0 && `, ${(stats.skipped + stats.cancelled).toLocaleString()} skipped or cancelled`}.
        {summary.with_warnings > 0 && (
          <span className="text-warn"> {summary.with_warnings.toLocaleString()} of them need review; use the "Needs review" filter.</span>
        )}
        {!!stats.rejected && (
          <span className="text-bad"> {stats.rejected.toLocaleString()} rejected: kept for inspection, not exported.</span>
        )}
      </p>
      {summary.failures.length > 0 && (
        <ul className="mt-2 flex flex-wrap gap-x-5 gap-y-1">
          {summary.failures.map((f) => (
            <li key={f.category}><span className="font-semibold text-bad tabular-nums">{f.count.toLocaleString()}</span> {f.title}</li>
          ))}
        </ul>
      )}
      {summary.audio_retryable > 0 && (
        <Button className="mt-3" onClick={onRetryAudio}>
          <AudioLines size={15} /> Retry {summary.audio_retryable.toLocaleString()} using audio transcription
        </Button>
      )}
    </Card>
  );
}
