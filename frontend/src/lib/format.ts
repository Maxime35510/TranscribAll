export function clock(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

export function human(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ${Math.round(seconds % 60)} s`;
  return `${Math.floor(seconds / 3600)} h ${Math.floor((seconds % 3600) / 60)} min`;
}

export const date = (epoch: number) =>
  new Date(epoch * 1000).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export const METHODS: Record<string, string> = {
  manual_captions: "Original captions",
  auto_captions: "Auto captions",
  whisper: "Whisper audio",
};

/** Captions whose language could not be confirmed as the spoken one are never called original. */
export const methodLabel = (method: string, provenance?: string | null) =>
  method === "manual_captions" && provenance === "unverified" ? "Captions (unverified language)" : METHODS[method] ?? method;

export const LANGUAGES: [string, string][] = [
  ["auto", "Detect automatically"], ["en", "English"], ["fr", "French"], ["es", "Spanish"], ["de", "German"],
  ["it", "Italian"], ["pt", "Portuguese"], ["nl", "Dutch"], ["pl", "Polish"], ["ru", "Russian"],
  ["uk", "Ukrainian"], ["tr", "Turkish"], ["ar", "Arabic"], ["he", "Hebrew"], ["fa", "Persian"],
  ["hi", "Hindi"], ["bn", "Bengali"], ["ur", "Urdu"], ["id", "Indonesian"], ["vi", "Vietnamese"],
  ["th", "Thai"], ["zh", "Chinese"], ["ja", "Japanese"], ["ko", "Korean"], ["sv", "Swedish"],
  ["no", "Norwegian"], ["da", "Danish"], ["fi", "Finnish"], ["el", "Greek"], ["cs", "Czech"],
  ["ro", "Romanian"], ["hu", "Hungarian"],
];
