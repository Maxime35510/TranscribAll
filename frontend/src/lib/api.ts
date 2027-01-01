// Whether the server answers at all. Live updates (the WebSocket) are a separate matter.
let reachable = true;
const watchers = new Set<() => void>();
export const server = {
  reachable: () => reachable,
  subscribe: (watch: () => void) => (watchers.add(watch), () => void watchers.delete(watch)),
};
function setReachable(value: boolean) {
  if (value === reachable) return;
  reachable = value;
  watchers.forEach((watch) => watch());
}

export type Stats = {
  total: number; completed: number; failed: number; skipped: number; cancelled: number;
  processing: number; pending: number; cached: number; processed: number; percent: number;
  elapsed_seconds: number; eta_seconds: number | null; active_workers: number; cooldown_seconds?: number;
  needs_review?: number; rejected?: number;
  retrying?: number; next_retry_seconds?: number | null;
  paused_seconds?: number; queued_seconds?: number; retry_seconds?: number; cooldown_wait_seconds?: number;
  gpu_failed?: Record<string, string>;
};

export type ExportResult = { path?: string; folder?: string; error?: string; saving?: boolean; manual?: boolean };

export type Options = {
  export_folder?: string; auto_export?: boolean; export_result?: ExportResult;
  profile: "fast" | "balanced" | "high"; language: string;
  force_audio: boolean; audio_authorized: boolean; force_fresh: boolean;
};

export type InvalidEntry = { line: number; value: string; reason: string };

export type Batch = {
  id: number; name: string; status: "running" | "paused" | "completed" | "cancelled";
  pause_reason: string | null; created_at: number; finished_at: number | null;
  options: Options; invalid: InvalidEntry[]; invalid_count: number; duplicates: number; stats: Stats;
  summary: null | {
    failures: { category: string; title: string; count: number }[];
    audio_retryable: number; with_warnings: number;
  };
};

export type Quality = "completed" | "needs_review" | "rejected";

export type Evidence = {
  coverage_evidence?: string; gaps?: [number, number][]; uncovered_speech?: [number, number][];
  provenance?: string; notes?: string[]; device?: string; compute_type?: string; preprocessing?: "level" | "none";
  vad?: boolean; skipped_as_silence_seconds?: number; parts?: number; low_confidence_segments?: number;
  language_probability?: number;
};

export type Item = {
  id: number; batch_id: number; position: number; video_id: string; url: string;
  title: string | null; duration: number | null; language: string | null; status: string;
  method: string | null; progress: number | null; attempts: number; processing_seconds: number;
  cached: number; transcript_id: number | null; note: string | null; priority: number;
  next_retry_at: number | null; audio_authorized: number; usable: boolean; warnings: string[];
  quality: Quality | null; outcome: Quality | "failed" | null; provenance: string | null;
  rejected_id: number | null; earlier_result: boolean; verified: boolean;
  error: { category: string; title: string; message: string; detail: string | null } | null;
};

export type ItemDetail = Item & {
  history: { attempt: number; stage: string; category: string; detail: string | null; created_at: number }[];
};

export type Segment = { start: number; end: number; text: string; flags: string[] };

export type TranscriptRow = {
  id: number; video_id: string; url: string; title: string | null; duration: number | null;
  language: string | null; method: string; model: string | null; warnings: string[];
  created_at: number; excerpt: string; quality: Quality; provenance: string | null; verified_at: number | null;
};

export type Version = {
  provenance: string | null;
  id: number; method: string; model: string | null; language: string | null; quality: Quality;
  usable: number; verified_at: number | null; created_at: number; words: number; warnings: string[];
  settings: { beam?: number; vad?: boolean; preprocessing?: "level" | "none" };
};

export type Comparison = {
  words: [number, number]; differing_words: [number, number];
  changes: { op: "equal" | "delete" | "insert" | "replace"; a: string; b: string }[];
};

export type Transcript = Omit<TranscriptRow, "excerpt"> & {
  text: string; segments: Segment[]; usable: number; evidence: Evidence;
};

export type Settings = {
  default_export_folder: string; auto_export: boolean;
  default_profile: Options["profile"]; default_language: string; fast_model: string;
  balanced_model: string; high_model: string; device: "auto" | "cpu" | "cuda"; vad_filter: boolean;
  audio_preprocessing: "level" | "none";
  auto_audio_fallback: boolean; metadata_workers: number; caption_workers: number;
  download_workers: number; max_retries: number; retry_base_seconds: number;
  request_interval_seconds: number; min_free_disk_mb: number; max_audio_minutes: number; include_headers: boolean;
  include_timestamps: boolean;
};

export type Model = {
  name: string; size_mb: number; note: string; downloaded: boolean;
  status: string | null; error: string | null; downloaded_mb: number | null;
  incomplete?: boolean; missing?: string[];
};

function errorMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null)?.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => `${d.loc?.slice(1).join(".")}: ${d.msg}`).join("; ");
  return `Request failed (${status})`;
}

async function send(path: string, method: string, body?: unknown): Promise<Response> {
  let response: Response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    setReachable(false);
    throw new Error("Cannot reach TranscribAll. Is start.bat still running?");
  }
  setReachable(true);
  if (!response.ok) throw new Error(errorMessage(await response.json().catch(() => null), response.status));
  return response;
}

export const api = {
  text: (path: string) => send(path, "GET").then((r) => r.text()),
  get: <T>(path: string) => send(path, "GET").then((r) => r.json() as Promise<T>),
  post: <T = unknown>(path: string, body?: unknown) => send(path, "POST", body ?? {}).then((r) => r.json() as Promise<T>),
  put: <T>(path: string, body: unknown) => send(path, "PUT", body).then((r) => r.json() as Promise<T>),
  del: (path: string) => send(path, "DELETE"),
  async saveFile(path: string, body: unknown, filename: string) {
    const blob = await (await send(path, "POST", body)).blob();
    const url = URL.createObjectURL(blob);
    const link = Object.assign(document.createElement("a"), { href: url, download: filename });
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
  },
};
