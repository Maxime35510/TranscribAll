// The same rules as the Windows app (backend/transcriball/urls.py), so nothing it accepts is lost here.
const hosts = ["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"];
export function videoId(raw) {
  raw = raw.replace(/^[<>"']+|[<>"']+$/g, "");
  if (/[\s\\\x00-\x1f]/.test(raw)) return;
  try {
    const url = new URL(raw.includes("://") ? raw : "https://" + raw);
    if (!["https:", "http:"].includes(url.protocol) || url.port || url.username || url.password) return;
    const path = url.pathname.split("/").filter(Boolean);
    let id;
    if (["youtu.be", "www.youtu.be"].includes(url.hostname) && path.length === 1) id = path[0];
    if (hosts.includes(url.hostname) && path.join("/") === "watch") id = url.searchParams.get("v");
    if ([...hosts, "youtube-nocookie.com", "www.youtube-nocookie.com"].includes(url.hostname)
        && path.length === 2 && ["shorts", "embed", "live", "v"].includes(path[0])) id = path[1];
    if (id && /^[\w-]{11}$/.test(id)) return id;
  } catch { /* Reported by line number, without repeating the input. */ }
}
const looksLikeUrl = text => /^(https?:\/\/|www\.)|youtu\.be\/|youtube\.com\//i.test(text);
export function checkLinks(text) {
  const unique = new Set(), invalid = [];
  let duplicates = 0;
  text.split(/\r?\n/).forEach((line, index) => {
    line = line.trim();
    if (!line || line.startsWith("#")) return;
    const tokens = line.split(/[\s,;]+/).filter(Boolean);
    for (const value of tokens.length > 1 && tokens.every(looksLikeUrl) ? tokens : [line]) {
      const id = videoId(value);
      if (!id) invalid.push(index + 1);
      else if (unique.has(id)) duplicates++;
      else unique.add(id);
    }
  });
  return {ids:[...unique], duplicates, invalid};
}
