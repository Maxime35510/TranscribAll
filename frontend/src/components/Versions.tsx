import { useState } from "react";
import { api, type Comparison, type Version } from "../lib/api";
import { date, methodLabel } from "../lib/format";
import { useData } from "../lib/hooks";
import { Badge, Button, LoadError, useFeedback } from "./ui";

const QUALITY = { completed: ["Checks passed", "ok"], needs_review: ["Needs review", "warn"], rejected: ["Rejected", "bad"] } as const;

function describe(v: Version) {
  return [
    methodLabel(v.method, v.provenance) + (v.model ? ` · ${v.model}` : ""),
    v.settings.preprocessing && (v.settings.preprocessing === "level" ? "volume evened out" : "original audio"),
    v.settings.vad !== undefined && (v.settings.vad ? "silence skipped" : "no silence filter"),
    v.settings.beam === 1 && "fast decoding",
    v.language,
    `${v.words.toLocaleString()} words`,
    date(v.created_at),
  ].filter(Boolean).join(" · ");
}

/** Every attempt is kept. The user compares them and chooses; no score picks one. */
export function Versions({ current, itemId, onShow }:
  { current: number; itemId?: number; onShow: (id: number) => void }) {
  const { data, error, reload } = useData(
    () => api.get<{ versions: Version[] }>(`/transcripts/${current}/versions`), String(current));
  const [other, setOther] = useState<number | null>(null);
  const { attempt } = useFeedback();
  if (error) return <LoadError error={error} retry={reload} />;
  if (!data || data.versions.length < 2) return null;

  return (
    <details className="mb-3 rounded-lg border border-line px-3 py-2 text-xs">
      <summary className="cursor-pointer font-medium">Other versions of this video ({data.versions.length - 1})</summary>
      <ul className="mt-2 space-y-2">
        {data.versions.map((v) => (
          <li key={v.id} className="flex flex-wrap items-center gap-2">
            <Badge tone={QUALITY[v.quality][1]}>{QUALITY[v.quality][0]}</Badge>
            <span className="text-muted">{describe(v)}</span>
            {v.id === current ? <Badge tone="accent">Shown</Badge> : (
              <>
                <Button small onClick={() => onShow(v.id)}>Show</Button>
                <Button small aria-pressed={other === v.id} onClick={() => setOther(other === v.id ? null : v.id)}>
                  {other === v.id ? "Hide differences" : "Compare"}
                </Button>
              </>
            )}
            {itemId !== undefined && !!v.usable && (
              <Button small onClick={() => attempt(() => api.post(`/items/${itemId}/use`, { transcript_id: v.id }),
                "This version is now used by the batch")}>
                Use in this batch
              </Button>
            )}
          </li>
        ))}
      </ul>
      {other !== null && other !== current && <Differences first={current} second={other} />}
    </details>
  );
}

function Differences({ first, second }: { first: number; second: number }) {
  const { data, error, reload } = useData(
    () => api.get<Comparison>(`/transcripts/${first}/compare/${second}`), `${first}:${second}`);
  if (error) return <LoadError error={error} retry={reload} />;
  if (!data) return <p className="mt-2 text-muted">Comparing…</p>;
  // Long identical stretches are shortened to their ends.
  const short = (text: string) => {
    const words = text.split(" ");
    return words.length <= 16 ? text : `${words.slice(0, 7).join(" ")} … ${words.slice(-7).join(" ")}`;
  };
  return (
    <div className="mt-2 border-t border-line pt-2">
      <p className="text-muted">
        {data.differing_words[0].toLocaleString()} words differ here, {data.differing_words[1].toLocaleString()} in
        the other version. <del className="text-bad">Struck through</del> is only in the shown version,{" "}
        <ins className="text-ok">underlined</ins> only in the other. A difference does not say which is right.
      </p>
      <div className="mt-1 max-h-72 overflow-auto leading-relaxed" dir="auto" tabIndex={0} aria-label="Differences">
        {data.changes.map((c, i) => c.op === "equal" ? <span key={i} className="text-muted">{short(c.a)} </span> : (
          <span key={i}>
            {c.a && <del className="text-bad">{c.a}</del>} {c.b && <ins className="text-ok">{c.b}</ins>}{" "}
          </span>
        ))}
      </div>
    </div>
  );
}
