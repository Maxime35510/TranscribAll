import { Pause, Play, RotateCcw, Square } from "lucide-react";
import { BatchExport } from "../components/BatchExport";
import { useParams } from "react-router-dom";
import { BatchProgress } from "../components/BatchProgress";
import { CompletionSummary } from "../components/CompletionSummary";
import { QueueTable } from "../components/QueueTable";
import { Button, Card, LoadError, PageHeader, useFeedback } from "../components/ui";
import { api, type Batch } from "../lib/api";
import { date, LANGUAGES } from "../lib/format";
import { useData, useLive, useThrottle } from "../lib/hooks";

export default function BatchDetail() {
  const id = Number(useParams().id);
  const { data: batch, error, reload, setData } = useData(() => api.get<Batch>(`/batches/${id}`), String(id));
  const refresh = useThrottle(reload, 500);
  const { attempt, confirm } = useFeedback();
  useLive((m) => {
    if (m.type === "batch" && m.batch.id === id) setData(m.batch);
    if (m.type === "refresh") refresh();
  });

  if (error && !batch) return <LoadError error={error} retry={reload} />;
  if (!batch || batch.id !== id) return <PageHeader title="Batch" subtitle="Loading…" />;

  const act = (action: string, message?: string) => attempt(async () => {
    await api.post(`/batches/${id}/${action}`);
    await reload();
  }, message);
  const cancel = async () => {
    if (await confirm({
      title: "Cancel this batch?", action: "Cancel batch", danger: true,
      body: "Waiting and running videos are cancelled. Finished transcripts are kept.",
    })) await act("cancel");
  };
  const unfinished = batch.status === "running" || batch.status === "paused";
  const retryWithAudio = async () => {
    if (await confirm({
      title: `Transcribe the audio of ${batch.summary?.audio_retryable} failed video(s)?`,
      action: "I am authorised, start",
      body: "Confirm that you are authorised to access the audio of these videos. Only an audio-only stream is downloaded. It is transcribed on this computer and then deleted.",
    })) await attempt(async () => {
      await api.post(`/batches/${id}/retry-failed-audio`, { authorize_audio: true });
      await reload();
    }, "Failed videos queued for audio transcription");
  };
  const language = LANGUAGES.find(([v]) => v === batch.options.language)?.[1] ?? batch.options.language;

  return (
    <>
      <PageHeader title={batch.name}
        subtitle={`${date(batch.created_at)} · ${batch.options.profile} profile · ${language}${batch.options.audio_authorized ? " · audio transcription allowed" : " · captions only"}`}>
        {batch.status === "running" && (
          <Button onClick={() => act("pause")} title="Running steps finish; nothing new starts"><Pause size={15} /> Pause</Button>
        )}
        {batch.status === "paused" && <Button variant="primary" onClick={() => act("resume")}><Play size={15} /> Resume</Button>}
        {unfinished && <Button variant="danger" onClick={cancel}><Square size={15} /> Cancel</Button>}
        <Button disabled={!batch.stats.failed} onClick={() => act("retry-failed", "Failed videos queued again")}>
          <RotateCcw size={15} /> Retry all failed
        </Button>
      </PageHeader>
      <div className="space-y-4">
        <BatchProgress batch={batch} />
        <BatchExport key={batch.id} batch={batch} />
        <CompletionSummary batch={batch} onRetryAudio={retryWithAudio} />
        {(batch.invalid_count > 0 || batch.duplicates > 0) && (
          <Card className="px-4 py-3">
            <details>
              <summary>{batch.invalid_count} invalid line(s) not imported · {batch.duplicates} duplicate(s) removed</summary>
              <ul className="mt-2 max-h-48 overflow-auto text-xs text-muted">
                {batch.invalid.map((e, i) => <li key={i} className="break-all">Line {e.line}: {e.value} — {e.reason}</li>)}
              </ul>
            </details>
          </Card>
        )}
        <Card><QueueTable key={id} batchId={id} /></Card>
      </div>
    </>
  );
}
