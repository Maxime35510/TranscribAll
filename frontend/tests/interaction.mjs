// Real mouse and keyboard input in a headless Chromium browser (Edge or Chrome) over the DevTools
// protocol, against the built interface and a mocked backend. No extra packages.
//   npm run build && npm run test:ui          BROWSER=<path> to choose the browser
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmdirSync } from "node:fs";
import { rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const ROOT = resolve(import.meta.dirname, "..", "..");
const PORT = Number(process.env.UI_TEST_PORT ?? 8797);
const BASE = `http://127.0.0.1:${PORT}`;
const PYTHON = process.env.TRANSCRIBALL_TEST_PYTHON || join(ROOT, ".venv", process.platform === "win32" ? "Scripts/python.exe" : "bin/python");
const BROWSERS = [process.env.BROWSER, "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe", "C:/Program Files/Google/Chrome/Application/chrome.exe"];

const work = mkdtempSync(join(tmpdir(), "transcriball-ui-"));
const children = [];
let failures = 0;

async function until(what, check, seconds = 15) {
  const end = Date.now() + seconds * 1000;
  let last;
  while (Date.now() < end) {
    try {
      const value = await check();
      if (value) return value;
    } catch (e) { last = e; }
    await sleep(100);
  }
  throw new Error(`timed out waiting for ${what}${last ? `: ${last.message}` : ""}`);
}

async function startServer(data) {
  const server = spawn(PYTHON, [join(ROOT, "frontend", "tests", "ui_server.py"), String(PORT)],
    { env: { ...process.env, TRANSCRIBALL_DATA: data }, stdio: ["ignore", "inherit", "inherit"] });
  children.push(server);
  await until("the test server", async () => (await fetch(`${BASE}/api/health`)).ok, 30);
  return server;
}

async function stop(child) {
  if (child.exitCode !== null || child.signalCode !== null) return;
  const gone = new Promise((done) => child.once("exit", done));
  child.kill();
  await gone;
}

const post = async (path, body, method = "POST") => {
  const response = await fetch(`${BASE}/api${path}`,
    { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!response.ok) throw new Error(`${method} ${path}: ${response.status} ${await response.text()}`);
  return response.json();
};

async function openBrowser() {
  const path = BROWSERS.find((p) => p && existsSync(p));
  if (!path) throw new Error("No Edge or Chrome found; set BROWSER to its path.");
  const profile = join(work, "profile");
  const browser = spawn(path, ["--headless=new", "--remote-debugging-port=0", `--user-data-dir=${profile}`,
    "--no-first-run", "--disable-background-networking", "--disable-sync", "--disable-component-update",
    "--window-size=1400,900", "about:blank"], { stdio: "ignore" });
  children.push(browser);
  const [port, target] = await until("the browser", () => {
    const lines = readFileSync(join(profile, "DevToolsActivePort"), "utf8").trim().split("\n");
    return lines.length === 2 && lines;
  });
  const socket = new WebSocket(`ws://127.0.0.1:${port}${target}`);
  await new Promise((done, fail) => { socket.onopen = done; socket.onerror = fail; });
  const pending = new Map();
  const events = [];
  let next = 0;
  socket.onmessage = ({ data }) => {
    const message = JSON.parse(data);
    if (!message.id) return void events.push(message);
    const { done, fail } = pending.get(message.id);
    pending.delete(message.id);
    message.error ? fail(new Error(message.error.message)) : done(message.result);
  };
  const send = (method, params = {}, sessionId) => new Promise((done, fail) => {
    pending.set(++next, { done, fail });
    socket.send(JSON.stringify({ id: next, method, params, sessionId }));
  });
  socket.onclose = () => {
    for (const request of pending.values()) request.fail(new Error("Browser closed"));
    pending.clear();
  };
  return { send, events, close: async () => {
    // Give Edge a chance to release descendants and flush its profile before a forced stop.
    void send("Browser.close").catch(() => {});
    try {
      await until("browser exit", () => browser.exitCode !== null || browser.signalCode !== null, 10);
    } finally {
      socket.close();
    }
  } };

}

async function openPage(browser, { beforeLoad } = {}) {
  const { targetId } = await browser.send("Target.createTarget", { url: "about:blank" });
  const { sessionId } = await browser.send("Target.attachToTarget", { targetId, flatten: true });
  const send = (method, params) => browser.send(method, params, sessionId);
  await send("Page.enable");
  await send("Network.enable");
  await send("Network.setBlockedURLs", { urls: ["*ytimg.com*", "*youtube.com*"] });
  // Opening a video is recorded instead of leaving this computer.
  await send("Page.addScriptToEvaluateOnNewDocument",
    { source: `window.__opened = []; window.open = (url) => { window.__opened.push(url); return null; };${beforeLoad ?? ""}` });
  await send("Emulation.setFocusEmulationEnabled", { enabled: true });

  const page = {
    send,
    async eval(expression) {
      const { result, exceptionDetails } = await send("Runtime.evaluate",
        { expression, returnByValue: true, awaitPromise: true });
      if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
      return result.value;
    },
    goto: (path) => send("Page.navigate", { url: BASE + path }),
    wait: (what, expression, seconds) => until(what, () => page.eval(expression), seconds),
    async click(expression) {
      const point = await page.wait(`something to click: ${expression}`, `(() => { const el = ${expression};
        if (!el) return null; el.scrollIntoView({ block: "center", inline: "nearest" });
        const r = el.getBoundingClientRect(); const x = r.x + r.width / 2, y = r.y + r.height / 2;
        return r.width && el.contains(document.elementFromPoint(x, y)) ? { x, y } : null; })()`);
      for (const type of ["mousePressed", "mouseReleased"]) {
        await send("Input.dispatchMouseEvent", { type, ...point, button: "left", clickCount: 1 });
      }
    },
    async press(key) {
      const codes = { Enter: 13, Escape: 27, ArrowDown: 40, ArrowUp: 38, End: 35, Home: 36, Tab: 9 };
      const text = key === "Enter" ? "\r" : undefined;
      await send("Input.dispatchKeyEvent", { type: text ? "keyDown" : "rawKeyDown", key, code: key, text,
        windowsVirtualKeyCode: codes[key] });
      await send("Input.dispatchKeyEvent", { type: "keyUp", key, code: key, windowsVirtualKeyCode: codes[key] });
    },
    focused: () => page.eval(`document.activeElement?.getAttribute("aria-label") ?? document.activeElement?.textContent`),
  };
  return page;
}

// Helpers that run in the page.
const trigger = (title) => `document.querySelector('[aria-haspopup="menu"][aria-label="Actions for ${title}"]')`;
const entry = (label) => `[...document.querySelectorAll('[role="menuitem"]')].find((b) => b.textContent.trim() === "${label}")`;
const row = (title) => `${trigger(title)}?.closest("tr")?.textContent`;
const toast = (text) => `document.querySelector('[aria-live="polite"].fixed')?.textContent.includes("${text}")`;
const dialogTitle = `(() => { const d = document.querySelector("dialog[open]");
  return d && document.getElementById(d.getAttribute("aria-labelledby"))?.textContent; })()`;

async function check(name, body) {
  try {
    await body();
    console.log(`  ok    ${name}`);
  } catch (e) {
    failures++;
    console.log(`  FAIL  ${name}: ${e.message}`);
    // Leave nothing open for the next check.
    await current?.eval(`document.querySelector('dialog [aria-label="Close"]')?.click();
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }))`).catch(() => {});
  }
}
let current = null;

const same = (actual, expected, what) => {
  if (actual !== expected) throw new Error(`${what}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`);
};

/** Every entry of the queue actions menu, used with the mouse or with the keyboard only. */
async function menuSuite(browser, mode) {
  console.log(`Queue actions menu, ${mode}`);
  const data = join(work, mode);
  const server = await startServer(data);
  await post("/settings", { ...(await (await fetch(`${BASE}/api/settings`)).json()), retry_base_seconds: 600 }, "PUT");
  const batch = await post("/batches", {
    name: "Interaction", options: { audio_authorized: true },
    text: ["doneAAAAAAA", "rejectAAAAA", "waitAAAAAA0", "waitAAAAAA1", "waitAAAAAA2"]
      .map((id) => `https://youtu.be/${id}`).join("\n"),
  });
  await until("the queue to settle", async () => {
    const { items } = await (await fetch(`${BASE}/api/batches/${batch.id}/items`)).json();
    return items.filter((i) => i.status === "completed").length === 1
      && items.filter((i) => i.status === "failed").length === 1
      && items.filter((i) => i.status === "pending" && i.next_retry_at).length === 3;
  }, 30);

  const page = (current = await openPage(browser));
  await browser.send("Browser.grantPermissions",
    { origin: BASE, permissions: ["clipboardReadWrite", "clipboardSanitizedWrite"] });
  await browser.send("Browser.setDownloadBehavior",
    { behavior: "allowAndName", downloadPath: work, eventsEnabled: true });
  await page.goto(`/batches/${batch.id}`);
  await page.wait("the queue", `!!${trigger("Complete captions")}`);

  const choose = async (title, label) => {
    if (mode === "mouse") {
      await page.click(trigger(title));
      await page.click(entry(label));
    } else {
      await page.eval(`${trigger(title)}.focus()`);
      await page.press("Enter");
      await page.wait("focus in the menu", `document.activeElement?.getAttribute("role") === "menuitem"`);
      const labels = await page.eval(`[...document.querySelectorAll('[role="menuitem"]')].map((b) => b.textContent.trim())`);
      const at = labels.indexOf(label);
      if (at < 0) throw new Error(`no "${label}" in [${labels.join(", ")}]`);
      for (let i = 0; i < at; i++) await page.press("ArrowDown");
      same(await page.focused(), await page.eval(`${entry(label)}.textContent`), "focused entry");
      await page.press("Enter");
    }
    await page.wait("the menu to close", `!document.querySelector('[role="menu"]')`);
  };
  const closeDialog = async (title) => {
    if (mode === "mouse") await page.click(`document.querySelector('dialog [aria-label="Close"]')`);
    else await page.press("Escape");
    await page.wait("the dialog to close", `!document.querySelector("dialog[open]")`);
    await page.wait("the focus to return", `document.activeElement === ${trigger(title)}`, 3);
  };
  const opensDialog = async (title, label, heading) => {
    await choose(title, label);
    await page.wait(`a dialog named "${heading}"`, `${dialogTitle}?.includes("${heading}")`);
    await page.wait("focus inside the dialog", `document.querySelector("dialog[open]").contains(document.activeElement)`, 3);
    await closeDialog(title);
  };

  const done = "Complete captions", rejected = "Only one sentence recognised";
  await check("Preview transcript", () => opensDialog(done, "Preview transcript", done));
  await check("Copy transcript", async () => {
    await choose(done, "Copy transcript");
    await page.wait("the confirmation", toast("Transcript copied"));
    const { items } = await (await fetch(`${BASE}/api/batches/${batch.id}/items`)).json();
    const id = items.find((i) => i.title === done).transcript_id;
    const { text } = await (await fetch(`${BASE}/api/transcripts/${id}`)).json();
    const copied = await page.eval("navigator.clipboard.readText()");
    const plain = await (await fetch(BASE + "/api/transcripts/" + id + "/download?headers=false&timestamps=false")).text();
    same(copied.replace(/\r/g, ""), plain.replace(/\r/g, ""), "clipboard including review and provenance");
    if (!copied.replace(/\r/g, "").includes(text.replace(/\r/g, "").slice(0, 200))) {
      throw new Error(`the clipboard does not hold the transcript: ${JSON.stringify(copied.slice(0, 120))}`);
    }
  });
  await check("Download TXT", async () => {
    const before = browser.events.filter((e) => e.method === "Browser.downloadWillBegin").length;
    await choose(done, "Download TXT");
    await until("a download", () =>
      browser.events.filter((e) => e.method === "Browser.downloadWillBegin").length > before);
  });
  await check("Open on YouTube", async () => {
    await choose(done, "Open on YouTube");
    same(await page.eval("window.__opened.at(-1)"), "https://www.youtube.com/watch?v=doneAAAAAAA", "opened");
  });
  await check("Preview rejected attempt", () => opensDialog(rejected, "Preview rejected attempt", rejected));
  await check("Retry using audio transcription", () =>
    opensDialog(done, "Retry using audio transcription", "Retry using audio transcription"));
  await check("Transcribe again", async () => {
    await choose(done, "Transcribe again");
    await page.wait("the confirmation", toast("Queued again"));
  });
  await check("Version provenance and verified clipboard", async () => {
    await page.wait("the unverified track", row(done) + '.includes("Captions (unverified language)")');
    await choose(done, "Preview transcript");
    const details = 'document.querySelector("dialog details")';
    await page.wait("both version labels", details + '?.textContent.includes("Original captions") && ' +
      details + '?.textContent.includes("Captions (unverified language)")');
    const button = (label) => '[...document.querySelectorAll("dialog button")].find(b => b.textContent.trim() === "' + label + '")';
    await page.click(button("I have checked it against the audio"));
    await page.wait("the check", "!!" + button("Remove my check"));
    await page.click(button("Copy"));
    await page.wait("verified clipboard", 'navigator.clipboard.readText().then(t => t.includes("Checked by a person:") && ' +
      't.includes("NEEDS REVIEW") && t.includes("original language not confirmed") && t.includes("Warning:"))');
    await closeDialog(done);
  });
  await check("Retry", async () => {
    await choose(rejected, "Retry");
    await page.wait("the confirmation", toast("Queued again"));
    await page.wait("the item to finish again", `${row(rejected)}.includes("Rejected")`);
  });
  await check("Skip a failed video", async () => {
    await choose(rejected, "Skip");
    await page.wait("the new status", `${row(rejected)}.includes("Skipped")`);
  });
  await check("Prioritize", async () => {
    await choose("waitAAAAAA0", "Prioritize");
    await page.wait("the confirmation", toast("Moved to the front of the queue"));
  });
  await check("Skip a queued video", async () => {
    await choose("waitAAAAAA1", "Skip");
    await page.wait("the new status", `${row("waitAAAAAA1")}.includes("Skipped")`);
  });
  await check("Cancel", async () => {
    await choose("waitAAAAAA2", "Cancel");
    await page.wait("the new status", `${row("waitAAAAAA2")}.includes("Cancelled")`);
  });
  await check("Menu keyboard pattern", async () => {
    const title = "waitAAAAAA2";
    await page.eval(`${trigger(title)}.focus()`);
    await page.press("Enter");
    await page.wait("focus on the first entry", `document.activeElement?.getAttribute("role") === "menuitem"`);
    const first = await page.focused();
    await page.press("End");
    await page.press("ArrowDown"); // wraps round
    same(await page.focused(), first, "after End, ArrowDown");
    await page.press("ArrowUp");
    await page.press("Home");
    same(await page.focused(), first, "after Home");
    await page.press("Escape");
    await page.wait("the menu to close", `!document.querySelector('[role="menu"]')`);
    same(await page.focused(), `Actions for ${title}`, "focus after Escape");
    await page.press("Enter");
    await page.press("Tab");
    await page.wait("the menu to close on Tab", `!document.querySelector('[role="menu"]')`);
    await page.click(trigger(title));
    await page.click("document.querySelector('h1')");
    await page.wait("the menu to close on an outside click", `!document.querySelector('[role="menu"]')`);
  });
  await stop(server);
}

/** U1: the interface gets back to work by itself. */
async function recoverySuite(browser) {
  console.log("Recovery");
  const data = join(work, "recovery");
  let server = await startServer(data);
  const indicator = `document.querySelector('aside [role="status"]').textContent`;

  await check("a failed first load offers a retry and recovers on its own", async () => {
    const page = await openPage(browser);
    await page.send("Network.setBlockedURLs", { urls: ["*/api/settings*"] });
    await page.goto("/new");
    await page.wait("the error", `!!document.querySelector('[role="alert"] button')`);
    await page.send("Network.setBlockedURLs", { urls: [] });
    await page.wait("the form", `!!document.querySelector("#urls")`, 20);
    await page.wait("the error to go", `!document.querySelector('[role="alert"]')`);
  });

  await check("a server restart is noticed and survived", async () => {
    const page = await openPage(browser);
    await page.goto("/batches");
    await page.wait("the live connection", `${indicator}.includes("Running locally")`);
    await stop(server);
    await page.wait("offline", `${indicator}.includes("Backend offline")`);
    server = await startServer(data);
    await post("/batches", { name: "Made while away", text: "https://youtu.be/doneAAAAAAA", options: {} });
    await page.wait("the connection again", `${indicator}.includes("Running locally")`);
    await page.wait("fresh data", `document.querySelector("main").textContent.includes("Made while away")`);
  });

  await check("without live updates the pages are polled", async () => {
    const page = await openPage(browser, { beforeLoad: `window.WebSocket = class {
      static CLOSED = 3; readyState = 3; constructor() { setTimeout(() => this.onclose?.(), 50); } close() {} };` });
    await page.goto("/batches");
    await page.wait("polling", `${indicator}.includes("Live updates paused")`);
    await post("/batches", { name: "Seen by polling", text: "https://youtu.be/doneAAAAAAA", options: {} });
    await page.wait("the new batch", `document.querySelector("main").textContent.includes("Seen by polling")`, 20);
  });

  await check("unsaved settings survive a reconnection", async () => {
    const page = await openPage(browser);
    await page.goto("/settings");
    const field = `[...document.querySelectorAll("label")].find((l) => l.textContent.startsWith("Automatic retries")).querySelector("input")`;
    await page.wait("the form", `!!(${field})`);
    same(await page.eval(`${field}.closest("details").open`), false, "advanced settings collapsed");
    await page.click(`${field}.closest("details").querySelector("summary")`);
    await page.click(field);
    await page.send("Input.insertText", { text: "7" });
    const typed = await page.eval(`${field}.value`);
    await page.eval(`window.dispatchEvent(new Event("online"))`);
    await sleep(1500);
    same(await page.eval(`${field}.value`), typed, "the edited value");
  });

  await check("TXT import names the batch and ZIP, Save As preserves the first copy", async () => {
    const page = await openPage(browser);
    await page.goto("/new");
    await page.wait("import form", '!!document.querySelector("#urls")');
    const button = (label) => `[...document.querySelectorAll("button")].find(b => b.textContent.trim() === "${label}" && !b.disabled)`;
    const drop = async (name) => page.eval(`(() => {
      const transfer = new DataTransfer();
      transfer.items.add(new File(["https://youtu.be/doneAAAAAAA"], "${name}.txt"));
      document.querySelector("#urls").dispatchEvent(new DragEvent("drop", { dataTransfer: transfer, bubbles: true }));
    })()`);
    await drop("First");
    await page.wait("first file", 'document.body.innerText.includes("First.txt")');
    await drop("Lectures");
    await page.wait("second file", 'document.body.innerText.includes("Lectures.txt")');
    same(await page.eval('document.querySelector("main details").open'), false, "batch options collapsed");
    await page.click(button("Start transcribing 1"));
    await page.wait("batch title", 'document.querySelector("h1")?.textContent === "Lectures"');
    for (const filename of ["Lectures.zip", "Lectures (2).zip"]) {
      await page.click(button("Save As…"));
      await page.wait("save dialog", '!!document.querySelector("dialog[open]")');
      same(await page.eval('document.querySelector("dialog input").value'), "Lectures", "ZIP stem");
      if (filename === "Lectures.zip") {
        await page.click('document.querySelectorAll("dialog input")[1]');
        await page.send("Input.insertText", { text: work });
      }
      await page.click(button("Save ZIP"));
      await page.wait("save confirmation", `document.body.innerText.includes("${filename}")`);
      same(existsSync(join(work, filename)), true, "saved ZIP");
    }
    same(existsSync(join(work, "Lectures.zip")), true, "original ZIP kept");
  });

  await check("skipped videos are counted and a hand save answers a failed automatic one", async () => {
    const gone = join(work, "Gone");
    mkdirSync(gone);
    const batch = await post("/batches", { name: "Removed drive", options: {}, export_folder: gone, auto_export: true,
      text: "https://youtu.be/doneAAAAAAA https://youtu.be/waitAAAAAA1" });
    const { items } = await (await fetch(`${BASE}/api/batches/${batch.id}/items`)).json();
    rmdirSync(gone);
    await post(`/items/${items.find((i) => i.url.includes("waitAAAAAA1")).id}/skip`, {});
    const page = await openPage(browser);
    await page.goto(`/batches/${batch.id}`);
    const shown = (text) => `document.querySelector("main").innerText.includes("${text}")`;
    await page.wait("the failed automatic save", shown("Automatic export failed"), 20);
    await page.wait("the skipped count", `[...document.querySelectorAll("main dl > div")]
      .some((d) => d.querySelector("dt")?.textContent === "Skipped" && d.querySelector("dd").textContent === "1")`);
    await page.click(`[...document.querySelectorAll("button")].find((b) => b.textContent.trim() === "Save As…")`);
    await page.wait("save dialog", '!!document.querySelector("dialog[open]")');
    await page.eval(`document.querySelectorAll("dialog input")[1].select()`);
    await page.click('document.querySelectorAll("dialog input")[1]');
    await page.eval(`document.querySelectorAll("dialog input")[1].select()`);
    await page.send("Input.insertText", { text: `"${work}"` });
    await page.click(`[...document.querySelectorAll("button")].find((b) => b.textContent.trim() === "Save ZIP" && !b.disabled)`);
    await page.wait("the save", shown("ZIP saved"));
    same(await page.eval(shown("Automatic export failed")), false, "the old failure");
    same(existsSync(join(work, "Removed drive.zip")), true, "saved ZIP");
    await page.goto(`/batches/${batch.id}`);
    await page.wait("the recorded save after reloading", shown("ZIP saved"));
    same(await page.eval(shown("Automatic export failed")), false, "the old failure after reloading");
    await page.goto("/batches");
    await page.wait("history", `${shown("1 skipped")} && ${shown("ZIP saved")}`);
  });

  await check("an export with nothing to export is a disabled button", async () => {
    const batch = await post("/batches", { name: "Nothing", text: "https://youtu.be/waitAAAAAA0", options: {} });
    const page = await openPage(browser);
    await page.goto(`/batches/${batch.id}`);
    await page.wait("the button", `[...document.querySelectorAll("button")].some((b) => b.textContent.includes("Export ZIP") && b.disabled)`);
    same(await page.eval(`!!document.querySelector('a[href*="/export"]')`), false, "an export link");
  });
  await stop(server);
}

let browser;
let cleanupFailed = false;
async function cleanup(action) {
  try {
    await action();
  } catch (error) {
    cleanupFailed = true;
    console.error("Test cleanup failure:", error.message);
  }
}

try {
  browser = await openBrowser();
  await menuSuite(browser, "mouse");
  await menuSuite(browser, "keyboard");
  await recoverySuite(browser);
} catch (e) {
  failures++;
  console.error(e);
} finally {
  if (browser) await cleanup(() => browser.close());
  for (const child of children) await cleanup(() => stop(child));
  // Chromium descendants can still hold profile files after the parent has exited on Windows.
  await cleanup(() => rm(work, { recursive: true, force: true, maxRetries: 15, retryDelay: 150 }));
}
console.log(failures ? failures + " workflow failures" : "All workflow assertions passed");
if (cleanupFailed) console.error("Cleanup incomplete. Inspect " + work);
process.exitCode = failures ? 1 : cleanupFailed ? 2 : 0;
