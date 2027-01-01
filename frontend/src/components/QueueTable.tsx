import { ChevronDown, ChevronRight, Copy, Download, ExternalLink, Eye, MoreHorizontal } from "lucide-react";
import { Fragment, useEffect, useRef, useState, type KeyboardEvent as KeyPress, type ReactNode } from "react";
import { api, type Item, type ItemDetail } from "../lib/api";
import { clock, date, human, LANGUAGES, methodLabel } from "../lib/format";
import { useData, useDebounced, useLive, useThrottle } from "../lib/hooks";
import { copyTranscript, downloadUrl, TranscriptDialog } from "./TranscriptDialog";
import { Badge, Button, Check, Dialog, Empty, Input, LoadError, Pager, Select, StatusBadge, useFeedback } from "./ui";

const PAGE_SIZE = 50;
const ACTIVE = ["metadata", "captions", "downloading", "transcribing"];
const TERMINAL = ["completed", "failed", "skipped", "cancelled"];
const FILTERS = [["", "All statuses"], ["processing", "Processing"], ["pending", "Pending"], ["completed", "Transcribed"],
  ["warnings", "Needs review"], ["failed", "Failed"], ["rejected", "Rejected"], ["skipped", "Skipped"],
  ["cancelled", "Cancelled"], ["cached", "Cached"]];

export function QueueTable({ batchId }: { batchId: number }) {
  const [search, setSearch] = useState("");
  const [status, setStatus] = useState("");
  const [page, setPage] = useState(1);
  const [expanded, setExpanded] = useState<number | null>(null);
  const [preview, setPreview] = useState<{ id: number; itemId: number } | null>(null);
  const [retrying, setRetrying] = useState<{ item: Item; audio: boolean } | null>(null);
  const [menu, setMenu] = useState<{ item: Item; x: number; y: number; up: boolean } | null>(null);
  const trigger = useRef<HTMLButtonElement | null>(null);
  const menuBox = useRef<HTMLDivElement>(null);
  const term = useDebounced(search, 250);
  const { attempt, toast } = useFeedback();

  const query = new URLSearchParams({ search: term, status, page: String(page), page_size: String(PAGE_SIZE) });
  const { data, error, reload, setData } = useData(
    () => api.get<{ total: number; items: Item[] }>(`/batches/${batchId}/items?${query}`), `${batchId}?${query}`);
  useEffect(() => setPage(1), [term, status]);

  const refresh = useThrottle(reload, 1000);
  useLive((message) => {
    if (message.type === "refresh") return refresh();
    if (message.type !== "items") return;
    const changes = new Map(message.items.filter((i) => i.batch_id === batchId).map((i) => [i.id, i]));
    if (!changes.size) return;
    setData((current) => current && { ...current, items: current.items.map((i) => changes.get(i.id) ?? i) });
    if (status) refresh(); // rows may enter or leave the filter
  });

  const menuItems = () => [...(menuBox.current?.querySelectorAll<HTMLButtonElement>('[role="menuitem"]') ?? [])];
  // The focus moves into the menu when it opens, and back to its button when it is left by keyboard.
  useEffect(() => { menuItems()[0]?.focus({ preventScroll: true }); }, [menu?.item.id]);
  const leaveMenu = () => {
    trigger.current?.focus({ preventScroll: true });
    setMenu(null);
  };
  const menuKeys = (e: KeyPress) => {
    const entries = menuItems();
    const at = entries.indexOf(document.activeElement as HTMLButtonElement);
    const next = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: entries.length - 1 }[e.key];
    if (next !== undefined) {
      e.preventDefault();
      entries[(next + entries.length) % entries.length]?.focus({ preventScroll: true });
    } else if (e.key === "Escape") {
      e.preventDefault();
      leaveMenu();
    } else if (e.key === "Tab") leaveMenu(); // and let the focus move on from the button
  };

  useEffect(() => {
    if (!menu) return;
    const close = (e: Event) => {
      if (e instanceof KeyboardEvent) {
        if (e.key === "Escape") leaveMenu();
        return;
      }
      // A click on the menu or its buttons is theirs to handle. Closing here, in the capture phase,
      // would remove the item before its own handler ran.
      if (e.type === "click" && (e.target as Element).closest('[role="menu"], [aria-haspopup="menu"]')) return;
      // Focus can queue a scroll event before the menu opens. Only close if its anchor moved.
      if (e.type === "scroll" && trigger.current) {
        const rect = trigger.current.getBoundingClientRect();
        const y = menu.up ? window.innerHeight - rect.top : rect.bottom;
        if (y === menu.y && window.innerWidth - rect.right === menu.x) return;
      }
      // Scrolling or resizing closes the menu; the focus must not disappear with it.
      if (menuBox.current?.contains(document.activeElement)) leaveMenu();
      else setMenu(null);
    };
    const events = ["click", "keydown", "resize", "scroll"];
    events.forEach((n) => window.addEventListener(n, close, true));
    return () => events.forEach((n) => window.removeEventListener(n, close, true));
  }, [menu]);

  const act = (item: Item, action: string, body?: unknown, message?: string) =>
    attempt(async () => {
      await api.post(`/items/${item.id}/${action}`, body);
      await reload();
    }, message);

  const retry = (item: Item) => item.error?.category === "language_unknown"
    ? setRetrying({ item, audio: false }) : void act(item, "retry", undefined, "Queued again");
  const retryAudio = (item: Item) => setRetrying({ item, audio: true });

  return (
    <div>
      <div className="flex flex-wrap gap-2 border-b border-line p-3">
        <Input className="min-w-0 flex-1" type="search" placeholder="Search title or video ID" aria-label="Search videos"
          value={search} onChange={(e) => setSearch(e.target.value)} />
        <Select aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}>
          {FILTERS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Select>
      </div>
      {error && <div className="p-3"><LoadError error={error} retry={reload} /></div>}
      <div className="overflow-x-auto">
        <table className="w-full min-w-[960px] text-left [&_td]:px-2 [&_th]:px-2">
          <thead className="text-xs text-muted">
            <tr className="border-b border-line">
              {["Video", "Video ID", "Duration", "Language", "Status", "Method", "Progress", "Attempts", "Time", "Actions"]
                .map((h) => <th key={h} scope="col" className={`py-2 font-medium ${h === "Actions" ? "sticky right-0 bg-surface" : ""}`}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {data?.items.map((item) => (
              <Fragment key={item.id}>
                <tr className="border-b border-line align-middle">
                  <td className="px-3 py-2">
                    <div className="flex items-center gap-2.5">
                      <Button variant="ghost" small aria-label={`Show details of ${nameOf(item)}`} aria-expanded={expanded === item.id}
                        onClick={() => setExpanded(expanded === item.id ? null : item.id)}>
                        {expanded === item.id ? <ChevronDown size={14} /> : <ChevronRight size={14} />}
                      </Button>
                      <img loading="lazy" alt="" width={64} height={36} className="hidden h-9 w-16 shrink-0 rounded bg-surface-2 object-cover sm:block"
                        src={`https://i.ytimg.com/vi/${item.video_id}/default.jpg`}
                        onError={(e) => (e.currentTarget.style.visibility = "hidden")} />
                      <div className="w-44 min-w-0 xl:w-64">
                        <div className="truncate font-medium" title={item.title ?? item.url} dir="auto">
                          {item.title ?? <span className="text-muted">{item.status === "failed" ? "No title available" : "Title not read yet"}</span>}
                        </div>
                        {item.error && <div className={`truncate text-xs ${item.status === "failed" ? "text-bad" : "text-warn"}`}>{item.error.title}</div>}
                        {/* The status column scrolls out of view on narrow windows. */}
                        <div className="mt-0.5 flex items-center gap-1.5 text-xs text-muted md:hidden">
                          <StatusBadge status={item.outcome ?? item.status} />
                          {ACTIVE.includes(item.status) && item.progress != null && `${Math.floor(item.progress * 100)}%`}
                        </div>
                      </div>
                    </div>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs">{item.video_id}</td>
                  <td className="px-3 py-2 tabular-nums">{clock(item.duration)}</td>
                  <td className="px-3 py-2">{item.language ?? "—"}</td>
                  <td className="px-3 py-2">
                    <div className="flex flex-col items-start gap-1">
                      <StatusBadge status={item.outcome ?? item.status} />
                      {!!item.cached && <Badge>Cached</Badge>}
                      {item.earlier_result && <Badge tone="warn">Earlier transcript kept</Badge>}
                      {item.verified && <Badge tone="ok">Checked by you</Badge>}
                      {item.status === "pending" && item.next_retry_at && <Badge tone="warn">Retry scheduled</Badge>}
                    </div>
                  </td>
                  <td className="px-3 py-2 whitespace-nowrap">{item.method ? methodLabel(item.method, item.provenance) : "—"}</td>
                  <td className="px-3 py-2 tabular-nums">
                    {item.status === "completed" ? "100%" : ACTIVE.includes(item.status)
                      ? item.progress != null ? `${Math.floor(item.progress * 100)}%` : "Working…" : "—"}
                  </td>
                  <td className="px-3 py-2 tabular-nums">{item.attempts}</td>
                  <td className="px-3 py-2 tabular-nums">{item.processing_seconds ? human(item.processing_seconds) : "—"}</td>
                  <td className="sticky right-0 bg-surface py-2 shadow-[-8px_0_8px_-8px_rgb(0_0_0/0.25)]">
                    <div className="flex items-center justify-end gap-1">
                      {item.transcript_id && (
                        <Button variant="ghost" small
                          aria-label={`Preview ${item.transcript_id === item.rejected_id ? "rejected attempt" : "transcript"} of ${nameOf(item)}`}
                          title={item.transcript_id === item.rejected_id ? "Preview rejected attempt" : "Preview transcript"} onClick={() => setPreview({ id: item.transcript_id!, itemId: item.id })}><Eye size={15} /></Button>
                      )}
                      {item.status === "failed" && <Button small aria-label={`Retry ${nameOf(item)}`} onClick={() => retry(item)}>Retry</Button>}
                      <Button variant="ghost" small aria-label={`Actions for ${nameOf(item)}`} aria-haspopup="menu"
                        aria-expanded={menu?.item.id === item.id} title="More actions" data-item={item.id}
                        onClick={(e) => {
                          e.stopPropagation();
                          trigger.current = e.currentTarget;
                          const r = e.currentTarget.getBoundingClientRect();
                          const up = r.bottom > window.innerHeight - 330;
                          setMenu(menu?.item.id === item.id ? null : { item, x: window.innerWidth - r.right, y: up ? window.innerHeight - r.top : r.bottom, up });
                        }}>
                        <MoreHorizontal size={15} />
                      </Button>
                    </div>
                  </td>
                </tr>
                {expanded === item.id && (
                  <tr className="border-b border-line bg-surface-2/50">
                    <td colSpan={10} className="px-4 py-3"><Details item={item} /></td>
                  </tr>
                )}
              </Fragment>
            ))}
          </tbody>
        </table>
      </div>
      {data && data.items.length === 0 && <Empty>No videos match.</Empty>}
      {data && <Pager page={page} pageSize={PAGE_SIZE} total={data.total} onPage={setPage} />}

      {menu && (
        <div role="menu" ref={menuBox} aria-label={`Actions for ${nameOf(menu.item)}`} onKeyDown={menuKeys}
          className="fixed z-40 w-56 rounded-lg border border-line bg-surface py-1 shadow-xl"
          style={{ right: menu.x, [menu.up ? "bottom" : "top"]: menu.y }}
          // Before the entry acts: a dialog it opens returns the focus to the menu's button.
          onClickCapture={() => trigger.current?.focus({ preventScroll: true })} onClick={() => setMenu(null)}>
          <Menu item={menu.item} onPreview={(id) => setPreview({ id, itemId: menu.item.id })} onRetry={retry} onRetryAudio={retryAudio} onAct={act}
            onCopy={(id) => attempt(() => copyTranscript(id).then(() => toast("Transcript copied")))} />
        </div>
      )}
      {preview && <TranscriptDialog {...preview} onClose={() => { setPreview(null); void reload(); }} />}
      {retrying && (
        <RetryDialog {...retrying} onClose={() => setRetrying(null)}
          onSubmit={(body) => {
            void act(retrying.item, retrying.audio ? "retry-audio" : "retry", body, "Queued again");
            setRetrying(null);
          }} />
      )}
    </div>
  );
}

const nameOf = (item: Item) => item.title ?? item.video_id;

function MenuItem({ children, onClick, danger }: { children: ReactNode; onClick: () => void; danger?: boolean }) {
  return (
    <button role="menuitem" type="button" tabIndex={-1} onClick={onClick}
      className={`flex w-full items-center gap-2 px-3 py-1.5 text-left hover:bg-surface-2 focus:bg-surface-2 ${danger ? "text-bad" : ""}`}>
      {children}
    </button>
  );
}

function Menu({ item, onPreview, onRetry, onRetryAudio, onAct, onCopy }: {
  item: Item; onPreview: (id: number) => void; onRetry: (i: Item) => void; onRetryAudio: (i: Item) => void;
  onAct: (i: Item, action: string, body?: unknown, message?: string) => void; onCopy: (id: number) => void;
}) {
  const done = TERMINAL.includes(item.status);
  const id = item.transcript_id;
  return (
    <>
      {id && id !== item.rejected_id && <MenuItem onClick={() => onPreview(id)}><Eye size={14} /> Preview transcript</MenuItem>}
      {item.rejected_id &&
        <MenuItem onClick={() => onPreview(item.rejected_id!)}><Eye size={14} /> Preview rejected attempt</MenuItem>}
      {id && item.usable && <MenuItem onClick={() => onCopy(id)}><Copy size={14} /> Copy transcript</MenuItem>}
      {id && item.usable && <MenuItem onClick={() => window.location.assign(downloadUrl(id))}><Download size={14} /> Download TXT</MenuItem>}
      <MenuItem onClick={() => window.open(item.url, "_blank", "noopener,noreferrer")}><ExternalLink size={14} /> Open on YouTube</MenuItem>
      {done && <MenuItem onClick={() => onRetry(item)}>{item.status === "completed" ? "Transcribe again" : "Retry"}</MenuItem>}
      {done && <MenuItem onClick={() => onRetryAudio(item)}>Retry using audio transcription</MenuItem>}
      {!done && <MenuItem onClick={() => onAct(item, "prioritize", undefined, "Moved to the front of the queue")}>Prioritize</MenuItem>}
      {(!done || item.status === "failed") && <MenuItem onClick={() => onAct(item, "skip")}>Skip</MenuItem>}
      {!done && <MenuItem danger onClick={() => onAct(item, "cancel")}>Cancel</MenuItem>}
    </>
  );
}

function Details({ item }: { item: Item }) {
  const { data } = useData(() => api.get<ItemDetail>(`/items/${item.id}`), `${item.id}:${item.status}:${item.attempts}`);
  return (
    <div className="max-w-3xl space-y-2">
      <a className="text-accent underline break-all" href={item.url} target="_blank" rel="noopener noreferrer">{item.url}</a>
      {item.note && <p>{item.note}</p>}
      {item.error && <p><strong>{item.error.title}.</strong> {item.error.message}</p>}
      {item.warnings.length > 0 && <ul className="list-disc pl-5 text-warn">{item.warnings.map((w) => <li key={w}>{w}</li>)}</ul>}
      {item.error?.detail && (
        <details>
          <summary className="text-muted">Technical details</summary>
          <pre className="mt-1 max-h-60 overflow-auto rounded-lg bg-surface-2 p-3 text-xs whitespace-pre-wrap break-all">{item.error.detail}</pre>
        </details>
      )}
      {!!data?.history.length && (
        <details>
          <summary className="text-muted">Retry history ({data.history.length})</summary>
          <ul className="mt-1 text-xs text-muted">
            {data.history.map((h, i) => <li key={i}>{date(h.created_at)} · attempt {h.attempt} · {h.stage} · {h.category}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}

function RetryDialog({ item, audio, onClose, onSubmit }:
  { item: Item; audio: boolean; onClose: () => void; onSubmit: (body: unknown) => void }) {
  const [language, setLanguage] = useState("auto");
  const [authorized, setAuthorized] = useState(!!item.audio_authorized);
  const [preprocessing, setPreprocessing] = useState("");
  const [vad, setVad] = useState("");
  const [profile, setProfile] = useState("");
  const needsLanguage = item.error?.category === "language_unknown" && !audio;
  return (
    <Dialog title={audio ? "Retry using audio transcription" : "Retry video"} onClose={onClose}>
      <p className="mb-3 text-muted" dir="auto">{item.title ?? item.video_id}</p>
      <label className="mb-3 block">
        <span className="mb-1 block font-medium">Spoken language</span>
        <Select className="w-full" value={language} onChange={(e) => setLanguage(e.target.value)}>
          {LANGUAGES.map(([v, l]) => <option key={v} value={v}>{v === "auto" ? "Keep the current setting" : l}</option>)}
        </Select>
      </label>
      {audio && (
        <div className="mb-3 grid grid-cols-2 gap-3">
          <label className="col-span-2 block">
            <span className="mb-1 block font-medium">Model</span>
            <Select className="w-full" value={profile} onChange={(e) => setProfile(e.target.value)}>
              <option value="">As in this batch</option>
              <option value="fast">Fast model</option>
              <option value="balanced">Balanced model</option>
              <option value="high">High accuracy model</option>
            </Select>
          </label>
          <label className="block">
            <span className="mb-1 block font-medium">Volume</span>
            <Select className="w-full" value={preprocessing} onChange={(e) => setPreprocessing(e.target.value)}>
              <option value="">As in Settings</option>
              <option value="level">Even out quiet voices</option>
              <option value="none">Original audio</option>
            </Select>
          </label>
          <label className="block">
            <span className="mb-1 block font-medium">Silence filter</span>
            <Select className="w-full" value={vad} onChange={(e) => setVad(e.target.value)}>
              <option value="">As in Settings</option>
              <option value="on">Skip silence</option>
              <option value="off">Transcribe everything</option>
            </Select>
          </label>
        </div>
      )}
      {audio && (
        <Check checked={authorized} onChange={(e) => setAuthorized(e.target.checked)}
          label="I am authorised to access the audio of this video"
          hint="Only an audio-only stream is downloaded. It is transcribed on this computer and then deleted." />
      )}
      <div className="mt-5 flex justify-end gap-2">
        <Button onClick={onClose}>Cancel</Button>
        <Button variant="primary" disabled={(audio && !authorized) || (needsLanguage && language === "auto")}
          onClick={() => onSubmit({
            authorize_audio: audio && authorized, language: language === "auto" ? null : language,
            preprocessing: preprocessing || null, vad: vad ? vad === "on" : null, profile: profile || null,
          })}>
          Retry
        </Button>
      </div>
    </Dialog>
  );
}
