import { createContext, useCallback, useContext, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { api, server, type Batch, type Item } from "./api";

export type LiveMessage =
  | { type: "batch"; batch: Batch }
  | { type: "items"; items: Item[] }
  /** Too much changed to send item by item, or live updates are down: fetch the live views again. */
  | { type: "refresh" }
  /** The connection is (back) up: fetch everything shown again, whatever had failed. */
  | { type: "reconnected" };

type Listener = (message: LiveMessage) => void;
export type Connection = "connecting" | "live" | "polling" | "offline";

const LiveContext = createContext<{ subscribe: (l: Listener) => () => void; connection: Connection }>({
  subscribe: () => () => {},
  connection: "connecting",
});

/** One WebSocket for the whole app, with polling as long as only the server itself answers. */
export function LiveProvider({ children }: { children: ReactNode }) {
  const listeners = useRef(new Set<Listener>());
  const [socketOpen, setSocketOpen] = useState<boolean | null>(null);
  const reachable = useSyncExternalStore(server.subscribe, server.reachable);
  const emit = useCallback((m: LiveMessage) => listeners.current.forEach((l) => l(m)), []);
  const probe = () => void api.get("/health").catch(() => {});

  useEffect(() => {
    let socket: WebSocket;
    let timer: number;
    let closed = false;
    const open = () => {
      clearTimeout(timer);
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/api/ws`);
      socket.onopen = () => {
        setSocketOpen(true);
        probe();
        emit({ type: "reconnected" });
      };
      socket.onmessage = (event) => (JSON.parse(event.data).messages as LiveMessage[]).forEach(emit);
      socket.onclose = () => {
        setSocketOpen(false);
        if (closed) return;
        probe(); // a lost socket does not by itself mean the server is gone
        timer = window.setTimeout(open, 2000);
      };
    };
    const online = () => {
      probe();
      emit({ type: "reconnected" });
      if (socket.readyState === WebSocket.CLOSED) open();
    };
    open();
    window.addEventListener("online", online);
    return () => {
      closed = true;
      clearTimeout(timer);
      window.removeEventListener("online", online);
      socket.close();
    };
  }, [emit]);

  // Server gone: ask until it answers, then reload what is shown.
  const wasReachable = useRef(true);
  useEffect(() => {
    if (reachable) {
      if (!wasReachable.current) emit({ type: "reconnected" });
      wasReachable.current = true;
      return;
    }
    wasReachable.current = false;
    const timer = setInterval(probe, 3000);
    return () => clearInterval(timer);
  }, [reachable, emit]);

  // Server there but no live updates: poll.
  const polling = reachable && socketOpen === false;
  useEffect(() => {
    if (!polling) return;
    const timer = setInterval(() => emit({ type: "refresh" }), 5000);
    return () => clearInterval(timer);
  }, [polling, emit]);

  const subscribe = useCallback((listener: Listener) => {
    listeners.current.add(listener);
    return () => void listeners.current.delete(listener);
  }, []);

  const connection = !reachable ? "offline" : socketOpen ? "live" : socketOpen === null ? "connecting" : "polling";
  return <LiveContext.Provider value={{ subscribe, connection }}>{children}</LiveContext.Provider>;
}

export const useConnection = () => useContext(LiveContext).connection;

export function useLive(listener: Listener) {
  const { subscribe } = useContext(LiveContext);
  const latest = useRef(listener);
  latest.current = listener;
  useEffect(() => subscribe((m) => latest.current(m)), [subscribe]);
}

/** Fetch on mount, whenever `key` changes and on reconnection; stale responses are ignored.
 * A failed fetch is retried, less and less often. */
export function useData<T>(load: () => Promise<T>, key: string) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [failures, setFailures] = useState(0);
  const loader = useRef(load);
  loader.current = load;
  const sequence = useRef(0);

  const reload = useCallback(async () => {
    const current = ++sequence.current;
    try {
      const result = await loader.current();
      if (current === sequence.current) {
        setData(result);
        setError(null);
        setFailures(0);
      }
    } catch (e) {
      if (current === sequence.current) {
        setError((e as Error).message);
        setFailures((n) => n + 1);
      }
    }
  }, []);

  useEffect(() => {
    void reload();
  }, [key, reload]);

  useEffect(() => {
    if (!failures) return;
    const timer = setTimeout(reload, Math.min(2000 * 2 ** (failures - 1), 15000));
    return () => clearTimeout(timer);
  }, [failures, reload]);

  useLive((m) => {
    if (m.type === "reconnected") void reload();
  });

  return { data, error, reload, setData };
}

/** Run `action` at most once per `ms`, always including the latest call. */
export function useThrottle(action: () => void, ms: number) {
  const latest = useRef(action);
  latest.current = action;
  const timer = useRef<number | null>(null);
  useEffect(() => () => void (timer.current && clearTimeout(timer.current)), []);
  return useCallback(() => {
    if (timer.current) return;
    timer.current = window.setTimeout(() => {
      timer.current = null;
      latest.current();
    }, ms);
  }, [ms]);
}

export function useDebounced<T>(value: T, ms: number): T {
  const [result, setResult] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setResult(value), ms);
    return () => clearTimeout(timer);
  }, [value, ms]);
  return result;
}
