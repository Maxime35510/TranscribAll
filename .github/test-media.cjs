// Opt in only. Use the English and French FLEURS dev fixtures and the real pinned model.
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const { FIXTURES, ALLOW_MODEL_DOWNLOAD, MODEL_DIR, DEVICE } = process.env;
assert(
  FIXTURES && (ALLOW_MODEL_DOWNLOAD === "yes" || MODEL_DIR),
  "Set FIXTURES and explicitly authorize downloads or specify MODEL_DIR",
);
const files = [
  "fleurs_en/audio/dev/16131823300806444840.wav",
  "fleurs_fr/audio/dev/14203199903136889342.wav",
].map((f) => path.join(FIXTURES, f));
if (process.env.ENGLISH_VIDEO) files[0] = process.env.ENGLISH_VIDEO;
require("./serve-test.cjs")(async (browser, base) => {
  const p = await browser.newPage({ colorScheme: "dark" });
  const requests = [],
    errors = [];
  p.on("request", (r) => {
    if (!r.url().startsWith("blob:")) requests.push(r);
  });
  p.on("pageerror", (e) => errors.push(e.message));
  p.on("console", (m) => {
    if (m.type() === "error") console.log(m.text().slice(0, 100));
  });
  if (MODEL_DIR)
    await p.route("https://huggingface.co/**", async (r) => {
      await r.fulfill({
        path: path.join(MODEL_DIR, path.basename(r.request().url())),
        headers: { "Access-Control-Allow-Origin": "*" },
      });
    });
  await p.goto(base + "#media");
  await p.setInputFiles("#media", files);
  if (DEVICE) await p.selectOption("#device", DEVICE);
  assert(await p.isDisabled("#start"));
  assert(requests.every((r) => r.url().startsWith(base) && !r.url().includes("/runtime/")));
  await p.evaluate(() => {
    window.steps = [];
    new MutationObserver(() => window.steps.push(document.querySelector("#status").textContent)).observe(
      document.querySelector("#status"),
      { childList: true, subtree: true, characterData: true },
    );
  });
  await p.check("#consent");
  await p.click("#start");
  await p.waitForSelector("#cancel:disabled", { timeout: 300000 });
  console.log(browser.version(), await p.innerText("#status"), await p.innerText("#items"));
  const steps = await p.evaluate(() => window.steps);
  console.log("Observed", steps.length, "updates", steps.slice(-4));
  assert.match(await p.innerText("#status"), /2 drafts/);
  assert.match(await p.innerText("#items"), /English/);
  assert.match(await p.innerText("#items"), /French/);
  assert.match(await p.inputValue("#items textarea"), /insects|animals/i);
  assert.match(await p.locator("#items textarea").last().inputValue(), /plages|ports|zones/i);
  assert(steps.some((s) => s.includes("Downloading")));
  assert(steps.some((s) => s.includes("tokens")));
  assert.deepEqual(errors, []);
  assert(
    requests.every(
      (r) => r.method() === "GET" && (r.url().startsWith(base) || r.url().startsWith("https://")),
    ),
  );
  fs.mkdirSync("output/playwright", { recursive: true });
  await p.screenshot({
    path: "output/playwright/" + (process.env.BROWSER || "msedge") + "-drafts.png",
    fullPage: true,
  });
  const [zip] = await Promise.all([p.waitForEvent("download"), p.click("#zip")]);
  await zip.saveAs("output/playwright/" + (process.env.BROWSER || "msedge") + "-real.zip");
  await p.click("#clear");
  await p.waitForFunction(() => document.querySelector("#cache").innerText.includes("removed"));
});
