import type { Batch } from "../lib/api";
import { clock, human } from "../lib/format";
import { Card, ProgressBar, Stat, StatusBadge } from "./ui";
import type { ReactNode } from "react";

export function BatchProgress({ batch, title, actions }: { batch: Batch; title?: ReactNode; actions?: ReactNode }) {
  const s = batch.stats;
  const running = batch.status === "running";
  // Before anything has finished there is no honest percentage to show.
  const indeterminate = running && s.processed === 0 && s.processing > 0;
  const retrying = s.retrying ?? 0;
  const eta = !running || s.processed >= s.total ? "—"
    : retrying > 0 && retrying === s.pending && !s.processing ? "Waiting to retry"
    : s.eta_seconds === null ? "Not enough data yet"
    : `about ${human(s.eta_seconds)}${s.cooldown_seconds ? " after the cool-down" : ""}`;
  const notWorking = ([
    ["paused", s.paused_seconds], ["waiting behind another batch", s.queued_seconds],
    ["waiting to retry", s.retry_seconds], ["YouTube cool-down", s.cooldown_wait_seconds],
  ] as const).filter(([, seconds]) => seconds);
  const gpuFailed = Object.keys(s.gpu_failed ?? {});
  const facts: [string, ReactNode, string?][] = [
    ["Unique videos", s.total], ["Completed", s.completed - (s.needs_review ?? 0), "text-ok"],
    ["Needs review", s.needs_review ?? 0, "text-warn"], ["Failed", s.failed, "text-bad"],
  ];
  // Shown only when they happen, so the counts on screen always add up.
  if (s.skipped) facts.push(["Skipped", s.skipped]);
  if (s.cancelled) facts.push(["Cancelled", s.cancelled]);
  const details: [string, ReactNode][] = [
    ["Processing", s.processing], ["Pending", s.pending],
    ["Working time", clock(s.elapsed_seconds)], ["Estimated work left", eta], ["Active workers", s.active_workers],
  ];
  return (
    <Card className="p-4">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2">
          {title}
          <StatusBadge batch status={batch.status} />
        </div>
        <div className="flex flex-wrap items-center gap-2">{actions}</div>
      </div>
      <div className="flex items-center gap-3">
        <ProgressBar value={s.percent} indeterminate={indeterminate} label={`Progress of ${batch.name}`} />
        <span className="w-14 shrink-0 text-right text-base font-semibold tabular-nums">
          {indeterminate ? "…" : `${Math.floor(s.percent)}%`}
        </span>
      </div>
      <dl className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {facts.map(([label, value, tone]) => (
          <div key={label}>
            <dt className="text-xs text-muted">{label}</dt>
            <dd className={`text-xl font-semibold tabular-nums ${tone ?? ""}`}>{value}</dd>
          </div>
        ))}
      </dl>
      <details className="mt-3 text-xs text-muted">
        <summary className="cursor-pointer">Queue details{running ? ` · ${s.processing} processing · ${s.pending} pending` : ""}</summary>
        <dl className="mt-2 flex flex-wrap gap-x-6 gap-y-2">
          {details.map(([label, value]) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd className="font-medium tabular-nums text-fg">{value}</dd>
            </div>
          ))}
        </dl>
        {notWorking.length > 0 && (
          <p className="mt-2 text-xs text-muted">
            Not counted as working time: {notWorking.map(([label, seconds]) => `${label} ${clock(seconds)}`).join(" · ")}
          </p>
        )}
      </details>
      {running && retrying > 0 && (
        <p className="mt-3 text-muted">
          {retrying} video(s) will be tried again{s.next_retry_seconds != null && `, the next in ${human(s.next_retry_seconds)}`}.
        </p>
      )}
      {(running || batch.status === "paused") && gpuFailed.length > 0 && (
        <p role="status" className="mt-3 text-warn">
          The GPU failed with the {gpuFailed.join(", ")} model. It now runs on the CPU, which is much slower,
          until you save Settings or restart TranscribAll.
        </p>
      )}
      {running && s.processing === 0 && s.elapsed_seconds === 0 && !retrying && (
        <p className="mt-3 text-muted">Waiting to start. Earlier and prioritised videos go first.</p>
      )}
      {batch.pause_reason && <p className="mt-3 text-warn">{batch.pause_reason}</p>}
      {running && !!s.cooldown_seconds && (
        <p className="mt-3 text-warn">Slowing down for YouTube: next request in {human(s.cooldown_seconds)}.</p>
      )}
      {batch.status === "paused" && s.processing > 0 && (
        <p className="mt-3 text-muted">Pausing: {s.processing} running step(s) will finish, then nothing new starts.</p>
      )}
    </Card>
  );
}

export function StatCards({ stats }: { stats: Batch["stats"] }) {
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <Stat label="Total videos" value={stats.total.toLocaleString()} />
      <Stat label="Completed" value={(stats.completed - (stats.needs_review ?? 0)).toLocaleString()} tone="ok" />
      <Stat label="Needs review" value={(stats.needs_review ?? 0).toLocaleString()} tone="warn" />
      <Stat label="Failed" value={stats.failed.toLocaleString()} tone="bad" />
      <Stat label="Processing" value={stats.processing.toLocaleString()} tone="accent" />
      <Stat label="Pending" value={stats.pending.toLocaleString()} />
      <Stat label="Skipped" value={(stats.skipped + stats.cancelled).toLocaleString()} />
      <Stat label="Cached" value={stats.cached.toLocaleString()} />
      <Stat label="Working time" value={clock(stats.elapsed_seconds)} />
    </div>
  );
}
