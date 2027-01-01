import { AudioLines, History as HistoryIcon, LayoutDashboard, Library as LibraryIcon, Moon, PlusCircle, Settings as SettingsIcon, Stethoscope, Sun } from "lucide-react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Route, Routes } from "react-router-dom";
import { Button, FeedbackProvider, PageHeader } from "./components/ui";
import "./index.css";
import { LiveProvider, useConnection, type Connection } from "./lib/hooks";
import { applyTheme, useTheme } from "./lib/theme";
import BatchDetail from "./pages/BatchDetail";
import Dashboard from "./pages/Dashboard";
import Diagnostics from "./pages/Diagnostics";
import History from "./pages/History";
import Library from "./pages/Library";
import NewBatch from "./pages/NewBatch";
import SettingsPage from "./pages/Settings";

const NAV = [
  ["/", "Dashboard", LayoutDashboard], ["/new", "New batch", PlusCircle], ["/batches", "Batch history", HistoryIcon],
  ["/library", "Library", LibraryIcon], ["/settings", "Settings", SettingsIcon], ["/diagnostics", "Diagnostics", Stethoscope],
] as const;

const CONNECTION: Record<Connection, [string, string]> = {
  connecting: ["Connecting…", "bg-warn"],
  live: ["Running locally", "bg-ok"],
  polling: ["Live updates paused, refreshing every 5 s", "bg-warn"],
  offline: ["Backend offline, trying again", "bg-bad"],
};

function Shell() {
  const connection = useConnection();
  const [label, dot] = CONNECTION[connection];
  const [, setTheme] = useTheme();
  const toggle = () => setTheme(document.documentElement.classList.contains("dark") ? "light" : "dark");
  return (
    <div className="min-h-screen md:grid md:grid-cols-[13rem_minmax(0,1fr)]">
      <aside className="border-b border-line bg-surface md:sticky md:top-0 md:flex md:h-screen md:flex-col md:border-r md:border-b-0">
        <div className="flex items-center justify-between gap-2 px-4 py-3">
          <span className="flex items-center gap-2 font-semibold"><AudioLines size={20} className="text-accent" /> TranscribAll</span>
          <Button variant="ghost" small aria-label="Switch light or dark theme" title="Switch theme" onClick={toggle}>
            <Sun size={15} className="hidden dark:block" /><Moon size={15} className="dark:hidden" />
          </Button>
        </div>
        <nav aria-label="Main" className="flex flex-wrap gap-1 px-2 pb-2 md:flex-col md:flex-nowrap">
          {NAV.map(([to, label, Icon]) => (
            <NavLink key={to} to={to} end={to === "/"}
              className={({ isActive }) => `flex items-center gap-2 rounded-lg px-3 py-2 font-medium whitespace-nowrap ${isActive ? "bg-surface-2 text-fg" : "text-muted hover:bg-surface-2 hover:text-fg"}`}>
              <Icon size={16} /> {label}
            </NavLink>
          ))}
        </nav>
        <div role="status" className="mt-auto hidden px-4 py-3 text-xs text-muted md:block">
          <span className={`mr-1.5 inline-block size-2 rounded-full ${dot}`} />
          {label}
        </div>
      </aside>
      <main className="min-w-0 p-4 md:p-6">
        {(connection === "offline" || connection === "polling") && <p role="status" className="mb-3 text-warn md:hidden">{label}</p>}
        <Routes>
          <Route path="/" element={<Dashboard />} />
          <Route path="/new" element={<NewBatch />} />
          <Route path="/batches" element={<History />} />
          <Route path="/batches/:id" element={<BatchDetail />} />
          <Route path="/library" element={<Library />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="/diagnostics" element={<Diagnostics />} />
          <Route path="*" element={<PageHeader title="Page not found" />} />
        </Routes>
      </main>
    </div>
  );
}

applyTheme();
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <LiveProvider>
        <FeedbackProvider>
          <Shell />
        </FeedbackProvider>
      </LiveProvider>
    </BrowserRouter>
  </StrictMode>,
);
