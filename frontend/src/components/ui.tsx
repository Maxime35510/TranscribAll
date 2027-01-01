import { AlertTriangle, ChevronLeft, ChevronRight, X } from "lucide-react";
import {
  createContext, useCallback, useContext, useEffect, useId, useRef, useState,
  type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes,
} from "react";

const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

const BUTTON = {
  primary: "bg-accent text-accent-fg hover:opacity-90",
  secondary: "border border-line bg-surface hover:bg-surface-2",
  ghost: "hover:bg-surface-2 text-muted hover:text-fg",
  danger: "border border-line bg-surface text-bad hover:bg-surface-2",
};

export function Button({ variant = "secondary", small, className, ...props }:
  ButtonHTMLAttributes<HTMLButtonElement> & { variant?: keyof typeof BUTTON; small?: boolean }) {
  return (
    <button type="button" {...props}
      className={cx("inline-flex items-center justify-center gap-1.5 rounded-lg font-medium whitespace-nowrap",
        "disabled:opacity-40 disabled:pointer-events-none", small ? "px-2 py-1 text-xs" : "px-3.5 py-2 text-sm",
        BUTTON[variant], className)} />
  );
}

export function Card({ children, className }: { children: ReactNode; className?: string }) {
  return <section className={cx("rounded-xl border border-line bg-surface", className)}>{children}</section>;
}

const FIELD = "rounded-lg border border-line bg-surface px-3 py-2 text-sm placeholder:text-muted";

export const Input = ({ className, ...props }: InputHTMLAttributes<HTMLInputElement>) =>
  <input {...props} className={cx(FIELD, className)} />;

export const Select = ({ className, ...props }: SelectHTMLAttributes<HTMLSelectElement>) =>
  <select {...props} className={cx(FIELD, className)} />;

export function Check({ label, hint, ...props }:
  InputHTMLAttributes<HTMLInputElement> & { label: ReactNode; hint?: ReactNode }) {
  return (
    <label className={cx("flex items-start gap-2.5", props.disabled && "opacity-50")}>
      <input type="checkbox" {...props} className="mt-0.5 size-4 shrink-0" />
      <span>
        <span className="block font-medium">{label}</span>
        {hint && <span className="block text-xs text-muted">{hint}</span>}
      </span>
    </label>
  );
}

const TONES: Record<string, string> = {
  ok: "text-ok", bad: "text-bad", warn: "text-warn", accent: "text-accent", muted: "text-muted",
};

export const STATUS_LABELS: Record<string, [string, keyof typeof TONES]> = {
  pending: ["Pending", "muted"], metadata: ["Reading info", "accent"],
  caption_queued: ["Waiting: captions", "muted"], captions: ["Fetching captions", "accent"],
  audio_queued: ["Waiting: audio", "muted"], downloading: ["Fetching audio", "accent"],
  transcribe_queued: ["Waiting: Whisper", "muted"], transcribing: ["Transcribing", "accent"],
  completed: ["Completed", "ok"], needs_review: ["Needs review", "warn"], rejected: ["Rejected", "bad"],
  failed: ["Failed", "bad"], skipped: ["Skipped", "muted"],
  cancelled: ["Cancelled", "muted"], running: ["Running", "accent"], paused: ["Paused", "warn"],
};

export function Badge({ tone = "muted", children }: { tone?: keyof typeof TONES; children: ReactNode }) {
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-md bg-surface-2 px-1.5 py-0.5 text-xs font-medium whitespace-nowrap", TONES[tone])}>
      {children}
    </span>
  );
}

export function StatusBadge({ status, batch }: { status: string; batch?: boolean }) {
  // A finished batch can contain failures, so it is never labelled "Completed".
  const [label, tone] = batch && status === "completed" ? ["Finished", "muted"] : STATUS_LABELS[status] ?? [status, "muted"];
  return <Badge tone={tone}>{label}</Badge>;
}

export function ProgressBar({ value, indeterminate, label }:
  { value: number; indeterminate?: boolean; label: string }) {
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100}
      aria-valuenow={indeterminate ? undefined : Math.floor(value)}
      className="h-2 w-full overflow-hidden rounded-full bg-surface-2">
      <div className={cx("h-full rounded-full bg-accent", indeterminate && "indeterminate")}
        style={indeterminate ? undefined : { width: `${value}%` }} />
    </div>
  );
}

export function Stat({ label, value, tone }: { label: string; value: ReactNode; tone?: keyof typeof TONES }) {
  return (
    <Card className="px-4 py-3">
      <div className="text-xs font-medium text-muted">{label}</div>
      <div className={cx("mt-1 text-2xl font-semibold tabular-nums", tone && TONES[tone])}>{value}</div>
    </Card>
  );
}

export function PageHeader({ title, subtitle, children }:
  { title: ReactNode; subtitle?: ReactNode; children?: ReactNode }) {
  return (
    <header className="mb-5 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold break-words">{title}</h1>
        {subtitle && <p className="text-muted">{subtitle}</p>}
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </header>
  );
}

export const Empty = ({ children }: { children: ReactNode }) =>
  <div className="px-6 py-10 text-center text-muted">{children}</div>;

export const ErrorNote = ({ children }: { children: ReactNode }) => (
  <div role="alert" className="mb-4 flex items-start gap-2 rounded-lg border border-line bg-surface px-3 py-2 text-bad">
    <AlertTriangle size={16} className="mt-0.5 shrink-0" /> <span>{children}</span>
  </div>
);

export const LoadError = ({ error, retry }: { error: string; retry: () => void }) => (
  <ErrorNote>{error} <Button small className="ml-1" onClick={retry}>Try again</Button></ErrorNote>
);

export function Pager({ page, pageSize, total, onPage }:
  { page: number; pageSize: number; total: number; onPage: (p: number) => void }) {
  const pages = Math.max(1, Math.ceil(total / pageSize));
  const go = (value: number) => onPage(Math.min(pages, Math.max(1, value || 1)));
  return (
    <div className="flex items-center justify-between gap-3 border-t border-line px-4 py-2.5 text-xs text-muted">
      <span>{total.toLocaleString()} result{total === 1 ? "" : "s"}</span>
      <div className="flex items-center gap-2">
        <Button small aria-label="Previous page" disabled={page <= 1} onClick={() => onPage(page - 1)}><ChevronLeft size={14} /></Button>
        <label className="flex items-center gap-1">Page
          <input key={page} type="number" min={1} max={pages} defaultValue={page} aria-label="Go to page"
            className="w-16 rounded-md border border-line bg-surface px-1.5 py-0.5 text-center"
            onKeyDown={(e) => e.key === "Enter" && go(Number(e.currentTarget.value))}
            onBlur={(e) => Number(e.target.value) !== page && go(Number(e.target.value))} />
          of {pages.toLocaleString()}
        </label>
        <Button small aria-label="Next page" disabled={page >= pages} onClick={() => onPage(page + 1)}><ChevronRight size={14} /></Button>
      </div>
    </div>
  );
}

/** Native <dialog>: focus trapping and Escape come for free. */
export function Dialog({ title, onClose, children, wide }:
  { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const heading = useId();
  useEffect(() => {
    const opener = document.activeElement as HTMLElement | null;
    if (!ref.current?.open) ref.current?.showModal();
    // The dialog is removed rather than closed, so the browser does not give the focus back itself.
    return () => void setTimeout(() => {
      // Escape may already have restored focus and the user may have opened another menu.
      if (opener?.isConnected && document.activeElement === document.body && !document.querySelector("dialog[open]")) {
        opener.focus({ preventScroll: true });
      }
    });
  }, []);
  return (
    <dialog ref={ref} onClose={onClose} aria-labelledby={heading}
      className={cx("m-auto w-[calc(100%-2rem)] rounded-xl border border-line bg-surface p-0 text-fg backdrop:bg-black/50",
        wide ? "max-w-3xl" : "max-w-md")}>
      <div className="flex items-start justify-between gap-3 border-b border-line px-5 py-3">
        <h2 id={heading} className="min-w-0 font-semibold break-words">{title}</h2>
        <Button variant="ghost" small aria-label="Close" onClick={onClose}><X size={16} /></Button>
      </div>
      <div className="max-h-[75vh] overflow-y-auto p-5">{children}</div>
    </dialog>
  );
}

type Confirm = { title: string; body: ReactNode; action: string; danger?: boolean };
type Feedback = {
  toast: (message: string, bad?: boolean) => void;
  confirm: (request: Confirm) => Promise<boolean>;
  /** Run an API action and report failures. */
  attempt: (action: () => Promise<unknown>, success?: string) => Promise<boolean>;
};

const FeedbackContext = createContext<Feedback>(null!);
export const useFeedback = () => useContext(FeedbackContext);

export function FeedbackProvider({ children }: { children: ReactNode }) {
  const [toasts, setToasts] = useState<{ id: number; message: string; bad?: boolean }[]>([]);
  const [request, setRequest] = useState<(Confirm & { done: (ok: boolean) => void }) | null>(null);

  const toast = useCallback((message: string, bad?: boolean) => {
    const id = Date.now() + Math.random();
    setToasts((t) => [...t.slice(-3), { id, message, bad }]);
    setTimeout(() => setToasts((t) => t.filter((x) => x.id !== id)), bad ? 7000 : 3000);
  }, []);
  const confirm = useCallback((r: Confirm) => new Promise<boolean>((done) => setRequest({ ...r, done })), []);
  const attempt = useCallback(async (action: () => Promise<unknown>, success?: string) => {
    try {
      await action();
      if (success) toast(success);
      return true;
    } catch (e) {
      toast((e as Error).message, true);
      return false;
    }
  }, [toast]);

  const answer = (ok: boolean) => {
    request?.done(ok);
    setRequest(null);
  };

  return (
    <FeedbackContext.Provider value={{ toast, confirm, attempt }}>
      {children}
      {request && (
        <Dialog title={request.title} onClose={() => answer(false)}>
          <div className="text-muted">{request.body}</div>
          <div className="mt-5 flex justify-end gap-2">
            <Button onClick={() => answer(false)}>Cancel</Button>
            <Button variant={request.danger ? "danger" : "primary"} onClick={() => answer(true)}>{request.action}</Button>
          </div>
        </Dialog>
      )}
      <div aria-live="polite" className="fixed right-4 bottom-4 z-50 flex max-w-sm flex-col gap-2">
        {toasts.map((t) => (
          <div key={t.id} className={cx("rounded-lg border border-line bg-surface px-4 py-2.5 shadow-lg", t.bad && "text-bad")}>
            {t.message}
          </div>
        ))}
      </div>
    </FeedbackContext.Provider>
  );
}
