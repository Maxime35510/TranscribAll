"use strict";
const $ = id => document.getElementById(id);
$("theme").onclick = () => {
  const light = document.documentElement.classList.toggle("light");
  $("theme").setAttribute("aria-label", light ? "Switch to dark theme" : "Switch to light theme");
};
for (let i = 0; i < 320; i++) {
  const x = i * 5, t = Math.min(i, 320 - i);
  const h = 6 + (1 + Math.sin(t * .39)) * (1 + Math.cos(t * .105 - 2)) * (24 + 16 * Math.cos(i * 4));
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M" + x + " " + (180 - h) + "v" + (2 * h));
  $("signal").append(path);
}

const stories = [
  ["Reading the night sky", "Let your eyes adjust before you open the chart. A faint group of stars will appear above the roof. Draw the triangle first, then fill in the dimmer points."],
  ["Mapping moonlight", "On Tuesday we drew the line between light and shadow. Two nights later it had moved past the crater. Compare the new sketch with the first one and mark the change."],
  ["Photographing star trails", "I set the tripod beside the old gate and framed the branches along the lower edge. Each exposure caught a short streak. Together they traced a curve around the pole."],
  ["A field notebook", "Give each observation its own page. Note the time, the direction you faced and the cloud cover. Leave a margin for questions you want to answer tomorrow."]
];
const hosts = ["youtube.com", "www.youtube.com", "m.youtube.com", "music.youtube.com"];
function videoId(raw) {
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
  } catch { /* Report by line number without echoing input. */ }
}

let ids = [], rows = [], profile, revision = 0;
function validate() {
  revision++;
  const seen = new Set(), invalid = [];
  let duplicates = 0;
  $("urls").value.split(/\r?\n/).forEach((line, index) => {
    line = line.trim();
    if (!line || line.startsWith("#")) return;
    const id = videoId(line);
    if (!id) invalid.push(index + 1);
    else if (seen.has(id)) duplicates++;
    else seen.add(id);
  });
  ids = [...seen];
  $("check").textContent = ids.length + " unique · " + duplicates + " duplicates · " + invalid.length + " invalid"
    + (invalid.length ? "\nSkipped lines " + invalid.slice(0, 12).join(", ") + (invalid.length > 12 ? "…" : "") : "")
    + (ids.length > 40 ? "\nLimit the demo to 40 videos." : "");
  $("start").disabled = !ids.length || ids.length > 40;
  $("items").replaceChildren();
  rows = [];
  $("zip").disabled = $("retry").disabled = true;
  $("overall").value = 0;
  $("percent").textContent = "0%";
  $("summary").textContent = $("start").disabled ? "Add 1–40 valid links." : "Ready to simulate with fictional text.";
}
$("urls").oninput = validate;
async function load(file) {
  if (!file) return;
  const ticket = ++revision;
  try {
    if (!/\.txt$/i.test(file.name) || file.size > 100000) throw Error();
    const text = await file.text();
    if (ticket !== revision) return;
    $("urls").value = text;
    validate();
  } catch {
    if (ticket === revision) {
      $("urls").value = "";
      validate();
      $("check").textContent = "Choose a readable UTF-8 TXT file up to 100 KB.";
    }
  }
}
$("sample").onclick = () => load(new File([stories.map((_,i) => "https://youtu.be/sample0000" + i).join("\n")], "sample.txt"));
$("file").onchange = e => { load(e.target.files[0]); e.target.value = ""; };
$("close").onclick = () => $("preview").close();
function createRow(id, index) {
  const [title, text] = stories[index % stories.length];
  const box = document.createElement("div");
  box.className = "entry";
  const head = document.createElement("div");
  head.className = "row";
  const name = document.createElement("strong");
  name.textContent = (index + 1) + ". " + title;
  const status = document.createElement("span");
  head.append(name, status);
  const bar = document.createElement("progress");
  bar.max = 100;
  bar.setAttribute("aria-label", "Progress for video " + (index + 1));
  const foot = document.createElement("div");
  foot.className = "row";
  const button = document.createElement("button");
  button.textContent = "Preview";
  button.setAttribute("aria-label", "Preview " + name.textContent);
  const row = { index, title, text, status, bar, button, progress: 0, outcome: "" };
  button.onclick = () => {
    $("title").textContent = title;
    $("transcript").textContent = row.outcome + " · " + text;
    $("preview").showModal();
  };
  foot.append(id, button);
  box.append(head, bar, foot);
  $("items").append(box);
  return row;
}
function run(retry) {
  if (!retry) {
    $("items").replaceChildren();
    rows = ids.map(createRow);
    profile = document.querySelector("input[name=profile]:checked").value;
  }
  const pending = rows.filter(r => !retry || r.outcome === "Failed");
  for (const row of pending) {
    row.progress = 0;
    row.outcome = "";
    row.button.disabled = true;
    row.status.className = "";
  }
  const controls = document.querySelectorAll(".controls button, .controls input, textarea");
  controls.forEach(c => c.disabled = true);
  $("retry").disabled = $("zip").disabled = true;
  $("summary").textContent = "Simulating · " + profile;
  const start = performance.now();
  const duration = {Fast: 1600, Balanced: 2800, "High accuracy": 4200}[profile];
  function tick() {
    const elapsed = performance.now() - start;
    pending.forEach((row,i) => {
      const n = row.index;
      row.progress = Math.max(0, Math.min(100, Math.floor((elapsed - i * 135) * 100 / (duration + n % 4 * 320))));
      row.bar.value = row.progress;
      if (row.progress === 100) {
        row.outcome = !retry && n % 4 === 2 ? "Failed" : n % 4 === 1 ? "Needs review" : "Completed";
        row.button.disabled = row.outcome === "Failed";
        row.status.className = row.button.disabled ? "failed" : "";
      }
      row.status.textContent = row.outcome || (row.progress ? row.progress + "%" : "Queued");
    });
    const percent = Math.floor(rows.reduce((a, r) => a + r.progress, 0) / rows.length);
    $("overall").value = percent;
    $("percent").textContent = percent + "%";
    if (percent < 100) return setTimeout(tick, 75);
    const count = state => rows.filter(r => r.outcome === state).length;
    $("summary").textContent = count("Completed") + " completed · " + count("Needs review") + " need review · " + count("Failed") + " failed";
    controls.forEach(c => c.disabled = false);
    $("retry").disabled = !count("Failed");
    $("zip").disabled = false;
  }
  tick();
}
$("start").onclick = () => run(false);
$("retry").onclick = () => run(true);

// Small, uncompressed UTF-8 ZIP. Only fixed sample titles and generated indices become paths.
function archive(files) {
  const encode = text => new TextEncoder().encode(text);
  const u16 = n => [n & 255, n >>> 8 & 255];
  const u32 = n => [...u16(n), ...u16(n >>> 16)];
  const data = [], directory = [];
  for (const [name, text] of files) {
    const filename = encode(name), bytes = encode(text);
    let crc = -1;
    for (const byte of bytes) {
      crc ^= byte;
      for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ ((crc & 1) ? 0xedb88320 : 0);
    }
    const common = [20,0,0,8,0,0,0,0,33,0,...u32(~crc),...u32(bytes.length),...u32(bytes.length),...u16(filename.length),0,0];
    directory.push(80,75,1,2,20,0,...common,0,0,0,0,0,0,0,0,0,0,...u32(data.length),...filename);
    data.push(80,75,3,4,...common,...filename,...bytes);
  }
  const end = [80,75,5,6,0,0,0,0,...u16(files.length),...u16(files.length),...u32(directory.length),...u32(data.length),0,0];
  return new Blob([new Uint8Array([...data,...directory,...end])], {type:"application/zip"});
}
$("zip").onclick = () => {
  const files = rows.filter(r => r.outcome !== "Failed").map(r => [
    String(r.index + 1).padStart(2,"0") + " - " + r.title + ".txt",
    ["SIMULATED · Original sample text", r.title, profile, r.outcome, "", r.text].join("\r\n")
  ]);
  const url = URL.createObjectURL(archive(files));
  const link = Object.assign(document.createElement("a"), {href:url, download:"TranscribAll-demo.zip"});
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 30000);
};
