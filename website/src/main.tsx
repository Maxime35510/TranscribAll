import { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { ArrowRight, ArrowUpRight, FileAudio, Menu, Moon, Sun, X, LockKeyhole, Download } from "lucide-react";
import { Artwork } from "./art";
import { GitHub, Windows, Profiles, docs, repo } from "./shared";
import { Information } from "./pages";
import { YouTube } from "./youtube";
import { Media } from "./media";
import "./style.css";

const pages = {
  home: "Home",
  workspace: "Workspace",
  features: "Features",
  downloads: "Downloads",
  docs: "Documentation",
  about: "About",
};
const aliases: Record<string, string> = {
  overview: "home",
  ways: "home",
  demo: "youtube",
  install: "downloads",
  faq: "docs",
  privacy: "about",
  media: "workspace",
  youtube: "workspace",
};
function route() {
  const hash = location.hash.slice(1);
  const current = hash === "demo" ? "youtube" : hash;
  const page = Object.hasOwn(aliases, current) ? aliases[current] : current;
  return { current, page: Object.hasOwn(pages, page) ? (page as keyof typeof pages) : "home" };
}

function Brand() {
  return (
    <a href="#home" className="brand flex items-center gap-2.5">
      <img src="logo.svg" alt="" width="34" height="34" />
      TranscribAll
    </a>
  );
}
function Header({ page }: { page: keyof typeof pages }) {
  const [open, setOpen] = useState(false);
  const [light, setLight] = useState(() => {
    try {
      const choice = localStorage.getItem("transcriball-theme");
      if (choice) return choice === "light";
    } catch {}
    return matchMedia("(prefers-color-scheme: light)").matches;
  });
  const menu = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    document.documentElement.classList.toggle("light", light);
  }, [light]);
  useEffect(() => {
    if (!open) return;
    const close = (e: Event) => {
      if (!e.composedPath().some((el) => el instanceof Element && el.matches("#menu,nav"))) setOpen(false);
    };
    const escape = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        menu.current?.focus();
      }
    };
    document.addEventListener("keydown", escape);
    document.addEventListener("focusin", close);
    document.addEventListener("click", close);
    return () => {
      document.removeEventListener("keydown", escape);
      document.removeEventListener("focusin", close);
      document.removeEventListener("click", close);
    };
  }, [open]);
  return (
    <header>
      <div className="wrap flex items-center justify-between gap-4">
        <Brand />
        <button
          id="menu"
          className="icon"
          ref={menu}
          aria-controls="nav"
          aria-label="Navigation"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
        >
          {open ? <X /> : <Menu />}
        </button>
        <nav id="nav" data-open={open} aria-label="Main" onClick={() => setOpen(false)}>
          {Object.entries(pages).map(([key, label]) => (
            <a key={key} href={"#" + key} aria-current={page === key ? "page" : undefined}>
              {label}
            </a>
          ))}
        </nav>
        <div className="flex items-center gap-3">
          <a className="github flex items-center gap-2" aria-label="GitHub repository" href={repo}>
            <GitHub />
            <span>GitHub</span>
            <ArrowUpRight size={14} />
          </a>
          <button
            id="theme"
            className="icon"
            aria-label={"Switch to " + (light ? "dark" : "light") + " theme"}
            onClick={() => {
              try {
                localStorage.setItem("transcriball-theme", light ? "dark" : "light");
              } catch {}
              setLight(!light);
            }}
          >
            {light ? <Moon /> : <Sun />}
          </button>
        </div>
      </div>
    </header>
  );
}
function PlayIcon() {
  return (
    <svg viewBox="0 0 26 24" aria-hidden="true">
      <rect x="1" y="4" width="24" height="16" rx="5" fill="currentColor" />
      <path d="M11 8v8l7-4Z" fill="var(--panel)" />
    </svg>
  );
}
const workflows = [
  [
    "youtube",
    "YouTube links",
    "Windows required",
    "Check videos and Shorts, then copy your batch to the Windows app.",
    "Prepare links",
    <PlayIcon />,
  ],
  [
    "media",
    "Audio & video",
    "Experimental",
    "Transcribe short recordings in this browser. Your files stay on this device.",
    "Transcribe a file",
    <FileAudio />,
  ],
  [
    "downloads",
    "Windows app",
    "v1.0.0-rc.2",
    "Run full YouTube batches, review transcripts and export a ZIP.",
    "Get the app",
    <Windows />,
  ],
] as const;
function Home() {
  return (
    <div className="wrap">
      <section className="hero relative">
        <Artwork />
        <div className="relative">
          <a className="badge inline-flex items-center gap-2" href={docs + "LICENSE"}>
            <i />
            Free &amp; open source
          </a>
          <h1>
            Transcribe locally.
            <br />
            <span>Keep it private.</span>
          </h1>
          <p>
            Turn YouTube videos into text on Windows, or transcribe your own recordings directly in your
            browser.
          </p>
          <div className="flex flex-wrap gap-3">
            <a className="btn primary" href="#workspace">
              Open workspace <ArrowRight />
            </a>
            <a className="btn" href="#downloads">
              <Download />
              Download for Windows
            </a>
          </div>
        </div>
      </section>
      <section tabIndex={-1} id="ways" className="ways">
        <div className="flex items-center gap-5 mb-5">
          <h2>Choose your workflow</h2>
          <div className="rule grow" />
        </div>
        <div className="grid md:grid-cols-3 gap-4">
          {workflows.map(([key, title, badge, description, action, icon]) => (
            <a className={"panel card " + key} key={key} href={"#" + key}>
              <div className="flex items-center justify-between gap-2">
                <div className="tile">{icon}</div>
                <small>{badge}</small>
              </div>
              <h3>{title}</h3>
              <p>{description}</p>
              <strong className="flex items-center gap-2">
                {action}
                <ArrowRight size={16} />
              </strong>
            </a>
          ))}
        </div>
      </section>
    </div>
  );
}
function App() {
  const [{ page, current }, setRoute] = useState(route);
  const media = current !== "youtube";
  useEffect(() => {
    const change = () => setRoute(route());
    window.addEventListener("hashchange", change);
    return () => window.removeEventListener("hashchange", change);
  }, []);
  useEffect(() => {
    document.title = (page === "home" ? "Local transcription" : pages[page]) + " · TranscribAll";
    const section = ["privacy", "faq", "ways"].includes(current) ? document.getElementById(current) : null;
    if (section) section.scrollIntoView();
    else window.scrollTo(0, 0);
    if (current) (section ?? document.querySelector("main"))?.focus({ preventScroll: true });
  }, [page, current]);
  return (
    <>
      <a
        className="skip"
        href="#main"
        onClick={(e) => {
          e.preventDefault();
          document.querySelector("main")?.focus();
        }}
      >
        Skip to content
      </a>
      <Header page={page} />
      <main id="main" tabIndex={-1}>
        {page === "home" ? <Home /> : page !== "workspace" && <Information page={page} />}
        <div className="wrap page workspace" hidden={page !== "workspace"}>
          <div className="flex items-center justify-between flex-wrap gap-3 mb-6">
            <h1>Workspace</h1>
            <a href="#privacy" className="muted flex items-center gap-2">
              <LockKeyhole size={15} />
              Local processing
            </a>
          </div>
          <div className="tabs flex" role="group" aria-label="Input type">
            <a id="fileMode" aria-current={media ? "page" : undefined} href="#media">
              <FileAudio />
              Audio &amp; video
            </a>
            <a id="linkMode" aria-current={!media ? "page" : undefined} href="#youtube">
              <PlayIcon />
              YouTube links
            </a>
          </div>
          <div hidden={!media} id="filePanel">
            <Media />
          </div>
          <div hidden={media} id="linkPanel">
            <YouTube />
          </div>
        </div>
      </main>
      <footer>
        <div className="wrap flex flex-wrap items-center justify-between gap-5">
          <div className="flex items-center gap-4">
            Made by Lou-Ming. <Profiles />
          </div>
          <div className="flex flex-wrap gap-x-6 gap-y-3">
            <a href={docs + "LICENSE"}>MIT License</a>
            <a href="#privacy">Privacy policy</a>
            <a href={docs + "SECURITY.md"}>Security policy</a>
            <a href="#about">Credits</a>
          </div>
        </div>
      </footer>
    </>
  );
}
createRoot(document.getElementById("root")!).render(<App />);
