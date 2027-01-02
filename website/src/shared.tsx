import { useEffect, useState } from "react";
import { Copy, Check } from "lucide-react";

export const profile = "https://github.com/maxime35510";
export const repo = profile + "/TranscribAll";
export const docs = repo + "/blob/main/";
export const linkedin = "https://www.linkedin.com/in/lou-ming-dastot/";
export const zip = repo + "/releases/download/v1.0.0-rc.2/TranscribAll-1.0.0-rc.2.zip";

export function GitHub() {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" fill="currentColor">
      <path d="M12 .6a11.7 11.7 0 0 0-3.7 22.8c.6.1.8-.25.8-.57v-2.2c-3.27.72-3.96-1.39-3.96-1.39-.53-1.35-1.3-1.71-1.3-1.71-1.06-.73.08-.72.08-.72 1.18.08 1.8 1.21 1.8 1.21 1.05 1.8 2.75 1.28 3.42.98.11-.76.41-1.28.75-1.57-2.61-.3-5.36-1.31-5.36-5.81 0-1.29.46-2.34 1.21-3.16-.12-.3-.53-1.5.12-3.12 0 0 .98-.32 3.22 1.2a11.2 11.2 0 0 1 5.86 0c2.24-1.52 3.22-1.2 3.22-1.2.65 1.62.24 2.82.12 3.12.75.82 1.21 1.87 1.21 3.16 0 4.51-2.75 5.5-5.37 5.8.43.36.8 1.08.8 2.18v3.23c0 .32.2.68.81.57A11.7 11.7 0 0 0 12 .6Z" />
    </svg>
  );
}
export function Windows() {
  return (
    <svg viewBox="0 0 22 22" aria-hidden="true" fill="currentColor">
      <path d="M1 1h9v9H1zm11 0h9v9h-9zM1 12h9v9H1zm11 0h9v9h-9z" />
    </svg>
  );
}
export function Profiles() {
  return (
    <div className="flex items-center gap-4">
      <a href={profile} aria-label="Lou-Ming on GitHub">
        <GitHub />
      </a>
      <a href={linkedin} aria-label="Lou-Ming on LinkedIn">
        <svg aria-hidden="true" viewBox="0 0 24 24" fill="currentColor">
          <path d="M3 1h18a2 2 0 0 1 2 2v18a2 2 0 0 1-2 2H3a2 2 0 0 1-2-2V3a2 2 0 0 1 2-2Zm2 8v10h3V9Zm1.5-5.2a1.8 1.8 0 1 0 0 3.6 1.8 1.8 0 0 0 0-3.6ZM10 9v10h3v-5.2c0-2.7 3.5-3 3.5 0V19h3v-6.3c0-4.9-5-4.8-6.5-2.5V9Z" />
        </svg>
      </a>
    </div>
  );
}

export function CopyButton({
  value,
  label,
  primary = false,
}: {
  value: string;
  label: string;
  primary?: boolean;
}) {
  const [result, setResult] = useState<{ text: string; ok: boolean }>();
  useEffect(() => {
    if (!result) return;
    if (result.text !== value) {
      setResult(undefined);
      return;
    }
    if (result.ok) {
      const timeout = setTimeout(() => setResult(undefined), 2500);
      return () => clearTimeout(timeout);
    }
  }, [result, value]);
  const copied = result?.text === value && result.ok;
  return (
    <>
      <button
        className={primary ? "btn primary" : "btn"}
        disabled={!value.trim()}
        onClick={async () => {
          try {
            await navigator.clipboard.writeText(value);
            setResult({ text: value, ok: true });
          } catch {
            setResult({ text: value, ok: false });
          }
        }}
      >
        {copied ? <Check /> : <Copy />}
        <span role="status">{copied ? "Copied" : label}</span>
      </button>
      {result?.text === value && !result.ok && (
        <label className="block w-full">
          Clipboard unavailable. Select and copy manually.
          <textarea readOnly value={value} onFocus={(e) => e.target.select()} />
        </label>
      )}
    </>
  );
}

export function download(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  Object.assign(document.createElement("a"), { href: url, download: name }).click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
}
