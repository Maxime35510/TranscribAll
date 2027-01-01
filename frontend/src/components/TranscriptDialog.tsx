import { Check as Tick, Copy, Download } from "lucide-react";
import { useState } from "react";
import { api, type Transcript } from "../lib/api";
import { clock, date, methodLabel } from "../lib/format";
import { useData } from "../lib/hooks";
import { Badge, Button, Check, Dialog, LoadError, useFeedback } from "./ui";
import { Versions } from "./Versions";

export async function copyTranscript(id: number) {
  const text = await api.text('/transcripts/' + id + '/download?headers=false&timestamps=false');
  await navigator.clipboard.writeText(text);
}

export function downloadUrl(id: number, timestamps?: boolean) {
  return `/api/transcripts/${id}/download${timestamps ? "?timestamps=true" : ""}`;
}

export function TranscriptDialog({ id: opened, itemId, onClose }:
  { id: number; itemId?: number; onClose: () => void }) {
  const [id, setId] = useState(opened);
  const { data, error, reload } = useData(() => api.get<Transcript>(`/transcripts/${id}`), String(id));
  const [timed, setTimed] = useState(false);
  const { attempt } = useFeedback();
  const low = data?.segments.filter((s) => s.flags.includes("low_confidence")).length ?? 0;
  const showSegments = timed || low > 0;

  return (
    <Dialog wide title={data?.title ?? "Transcript"} onClose={onClose}>
      {error && <LoadError error={error} retry={reload} />}
      {data && (
        <>
          <div className="mb-3 flex flex-wrap items-center gap-2">
            <Badge tone={data.quality === "completed" ? "ok" : data.quality === "rejected" ? "bad" : "warn"}>
              {data.quality === "completed" ? "Automated checks passed" : data.quality === "rejected" ? "Rejected" : "Needs review"}
            </Badge>
            <Badge>{methodLabel(data.method, data.evidence.provenance)}{data.model ? ` · ${data.model}` : ""}</Badge>
            <Badge>Language: {data.language ?? "unknown"}</Badge>
            <Badge>{clock(data.duration)}</Badge>
            <Badge>{date(data.created_at)}</Badge>
            {data.verified_at && <Badge tone="ok"><Tick size={12} /> Checked by you</Badge>}
          </div>
          {data.warnings.length > 0 && (
            <ul className="mb-3 list-disc pl-5 text-warn">
              {data.warnings.map((w) => <li key={w}>{w}</li>)}
            </ul>
          )}
          <Evidence data={data} />
          <div className="mb-3 flex flex-wrap items-center gap-2 text-xs">
            <span className="text-muted">
              {data.verified_at ? `You marked this as checked on ${date(data.verified_at)}.`
                : "No person has marked this transcript as checked."}
            </span>
            <Button small onClick={() => attempt(async () => {
              await api.put(`/transcripts/${data.id}/verified`, { verified: !data.verified_at });
              await reload();
            })}>
              {data.verified_at ? "Remove my check" : "I have checked it against the audio"}
            </Button>
          </div>
          <Versions current={data.id} itemId={itemId} onShow={setId} />
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <Check label="Show timestamps" checked={timed} onChange={(e) => setTimed(e.target.checked)} />
            <div className="flex gap-2">
              {!!data.usable && <Button small onClick={() => attempt(() => copyTranscript(data.id), "Transcript copied")}>
                <Copy size={14} /> Copy
              </Button>}
              {!!data.usable && (
                <a className="inline-flex items-center gap-1.5 rounded-lg border border-line px-2 py-1 text-xs font-medium hover:bg-surface-2"
                  href={downloadUrl(data.id, timed)} download>
                  <Download size={14} /> TXT
                </a>
              )}
            </div>
          </div>
          {low > 0 && <p className="mb-2 text-xs text-muted">Underlined passages had low recognition confidence; verify them against the audio.</p>}
          <div className="leading-relaxed" dir="auto">
            {showSegments ? data.segments.map((s, i) => (
              <span key={i} className={timed ? "flex gap-3 py-0.5" : ""}>
                {timed && <span className="w-16 shrink-0 text-xs text-muted tabular-nums">{clock(s.start)}</span>}
                <span className={s.flags.includes("low_confidence") ? "underline decoration-warn decoration-wavy underline-offset-4" : ""}>
                  {s.text}
                </span>
                {!timed && " "}
              </span>
            )) : <div className="whitespace-pre-wrap">{data.text}</div>}
          </div>
        </>
      )}
    </Dialog>
  );
}

/** What was checked, what was not, and where to listen. */
function Evidence({ data }: { data: Transcript }) {
  const e = data.evidence;
  const low = data.segments.filter((s) => s.flags.includes("low_confidence")).length;
  const heard = e.coverage_evidence === "speech detector on the audio";
  const spans = (heard ? e.uncovered_speech : e.gaps) ?? [];
  const how = [
    e.device && (e.device === "cuda" ? "GPU" : "CPU"),
    e.preprocessing && (e.preprocessing === "level" ? "volume evened out" : "original audio"),
    e.vad !== undefined && (e.vad ? "silence skipped" : "no silence filter"),
  ].filter(Boolean).join(" · ");
  return (
    <div className="mb-3 rounded-lg bg-surface-2 px-3 py-2 text-xs text-muted">
      <p className="font-medium text-fg">Completeness checks</p>
      <p>
        {heard ? "Completeness was compared with the speech an automatic detector found in the audio; it can miss quiet speech."
          : data.method === "whisper" ? "Completeness was not compared with the audio."
            : "Only the caption timing was checked. The text was not compared with the audio."}
        {" "}Names, numbers and dates are not verified.
      </p>
      {spans.length > 0 && (
        <p className="mt-1">
          {heard ? "Speech without text" : "No text"}:{" "}
          {spans.slice(0, 8).map(([from, to]) => `${clock(from)}–${clock(to)}`).join(", ")}
          {spans.length > 8 && ` and ${spans.length - 8} more`}
        </p>
      )}
      <p className="mt-2 font-medium text-fg">Recognition uncertainty</p>
      <p>
        {data.method !== "whisper" ? "Not applicable: these are captions, taken as they are."
          : low ? `${low} passage(s) had low recognition confidence. Confidence is not accuracy: other passages can be wrong too.`
            : "No passage had low recognition confidence. Confidence is not accuracy: words can still be wrong."}
      </p>
      <p className="mt-2 font-medium text-fg">Processing</p>
      <p>
        Finished without a technical error{e.parts && e.parts > 1 ? `, in ${e.parts} parts` : ""}.
        {how && ` ${how}.`}
      </p>
      {e.notes?.map((note) => <p key={note} className="mt-1">{note}</p>)}
      <a className="mt-1 inline-block text-accent underline" href={`/api/transcripts/${data.id}/source`} download>
        Download the text as received, before cleanup
      </a>
    </div>
  );
}
