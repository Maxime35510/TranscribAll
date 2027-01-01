import { useEffect, useState } from "react";

export type Theme = "system" | "light" | "dark";
const media = window.matchMedia("(prefers-color-scheme: dark)");
const stored = () => (localStorage.getItem("theme") as Theme | null) ?? "system";

export function applyTheme(theme: Theme = stored()) {
  document.documentElement.classList.toggle("dark", theme === "dark" || (theme === "system" && media.matches));
}
media.addEventListener("change", () => applyTheme());

export function useTheme() {
  const [theme, setTheme] = useState<Theme>(stored);
  useEffect(() => {
    const sync = () => setTheme(stored());
    window.addEventListener("themechange", sync);
    return () => window.removeEventListener("themechange", sync);
  }, []);
  const update = (next: Theme) => {
    localStorage.setItem("theme", next);
    applyTheme(next);
    window.dispatchEvent(new Event("themechange"));
  };
  return [theme, update] as const;
}
