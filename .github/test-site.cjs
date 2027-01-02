const fs = require("fs"),
  assert = require("node:assert/strict");
const out = "output/playwright/" + (process.env.BROWSER || "msedge") + "-";
fs.mkdirSync("output/playwright", { recursive: true });
require("./serve-test.cjs")(async (browser, base) => {
  let failures = 0;
  for (const width of [1440, 820, 390, 320]) {
    const p = await browser.newPage({
      viewport: { width, height: 950 },
      reducedMotion: "reduce",
      colorScheme: "dark",
    });
    const errors = [],
      external = [];
    p.on("pageerror", (e) => errors.push(e.message));
    p.on("response", (r) => {
      if (r.status() >= 400) errors.push(r.url());
    });
    p.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    p.on("request", (r) => {
      if (!r.url().startsWith(base) && !r.url().startsWith("blob:")) external.push(r.url());
    });
    await p.addInitScript({ path: require.resolve("../website/node_modules/axe-core/axe.min.js") });
    await p.addInitScript(() =>
      Object.defineProperty(navigator, "clipboard", {
        value: { writeText: async (text) => (window.copied = text) },
      }),
    );
    await p.goto(base, { waitUntil: "networkidle" });
    for (const theme of ["dark", "light"]) {
      if (theme === "light") await p.click("#theme");
      for (const page of [
        "home",
        "youtube",
        "media",
        ...(width === 1440 ? ["features", "downloads", "docs", "about"] : []),
      ]) {
        await p.goto(base + "#" + page);
        await p.waitForFunction(
          (page) =>
            document.querySelector("nav [aria-current]").hash ===
            "#" + (["youtube", "media"].includes(page) ? "workspace" : page),
          page,
        );
        await p.waitForSelector(
          page === "youtube" ? "#linkPanel" : page === "media" ? "#filePanel" : "main h1",
        );
        await p.evaluate(() => document.fonts.ready);
        await p.screenshot({ path: out + width + "-" + theme + "-" + page + ".png", fullPage: true });
        assert(
          await p.evaluate(
            () =>
              document.documentElement.scrollWidth <= innerWidth &&
              [...document.querySelectorAll(".panel")].every((e) => e.scrollWidth <= e.clientWidth + 1),
          ),
          page + width,
        );
        const v = await p.evaluate(async () =>
          (
            await axe.run(document, {
              runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
            })
          ).violations.map((x) => [x.id, x.nodes.map((n) => [n.target, n.failureSummary])]),
        );
        console.log(width, theme, page, JSON.stringify(v));
        failures += v.length;
      }
    }
    await p.goto(base + "#home");
    if (width < 1051) {
      await p.focus("#menu");
      await p.keyboard.press("Enter");
      await p.keyboard.press("Tab");
      assert.equal(await p.evaluate(() => document.activeElement.hash), "#home");
      await p.keyboard.press("Escape");
      assert.equal(await p.evaluate(() => document.activeElement.id), "menu");
      await p.click("#menu");
    }
    await p.focus('nav a[href="#workspace"]');
    await p.keyboard.press("Enter");
    await p.waitForSelector("#filePanel");
    assert(await p.isHidden("#progress"));
    assert(await p.isDisabled("#start"));
    await p.focus("#linkMode");
    await p.keyboard.press("Enter");
    await p.waitForSelector("#linkPanel");
    assert(await p.isDisabled("#saveLinks"));
    const txt =
      "https://youtu.be/Testing0001?secret=never\nhttps://youtube.com/watch?v=Testing0001\nhttps://evil.test/watch?v=Testing0002\nhttps://youtube.com/shorts/Testing0003";
    await p.fill("#urls", txt);
    assert.match(await p.innerText("#check"), /2 unique · 1 duplicates · 1 invalid/);
    await p.setInputFiles("#file", {
      name: "videos.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("https://www.youtube.com/live/Testing0004"),
    });
    await p.waitForFunction(() => document.querySelector("#check").textContent.includes("3 unique"));
    await p.setInputFiles("#file", {
      name: "videos.csv",
      mimeType: "text/csv",
      buffer: Buffer.from('title,url\n"track, one","https://youtu.be/Testing0005"'),
    });
    await p.waitForFunction(() => document.querySelector("#check").textContent.includes("4 unique"));
    await p.selectOption("#quality", "high");
    assert.match(await p.innerText("#handoff"), /High accuracy/);
    await p.getByText("Copy links for Windows").click();
    const [dl] = await Promise.all([p.waitForEvent("download"), p.click("#saveLinks")]);
    const list = fs.readFileSync(await dl.path(), "utf8");
    fs.writeFileSync(out + "handoff.txt", list);
    assert.equal(
      list,
      [1, 3, 4, 5].map((n) => "https://www.youtube.com/watch?v=Testing000" + n).join("\r\n"),
    );
    assert.equal(await p.evaluate(() => window.copied), list);
    assert.equal(dl.suggestedFilename(), "TranscribAll-links-only.txt");
    await p.click("#fileMode");
    await p.click("#linkMode");
    assert.match(await p.inputValue("#urls"), /Testing0005/);
    await p.goto(base + "#about");
    for (const [label, href] of [
      ["GitHub", "https://github.com/maxime35510"],
      ["LinkedIn", "https://www.linkedin.com/in/lou-ming-dastot/"],
    ])
      assert.equal(
        await p.locator('footer a[aria-label="Lou-Ming on ' + label + '"]').getAttribute("href"),
        href,
      );
    for (const hash of ["overview", "ways", "demo", "install", "faq", "privacy"]) {
      await p.goto(base + "#" + hash);
      await p.waitForSelector(
        { overview: ".hero", demo: "#linkPanel", install: 'a[href$=".zip"]' }[hash] || "#" + hash,
      );
    }
    assert.deepEqual(errors, []);
    assert.deepEqual(external, []);
    await p.close();
  }
  assert.equal(failures, 0);

  // The system theme is respected, and the page explains itself without JavaScript.
  const light = await browser.newPage({ colorScheme: "light" });
  await light.goto(base);
  assert(await light.evaluate(() => document.documentElement.classList.contains("light")));
  await light.close();
  const plain = await (await browser.newContext({ javaScriptEnabled: false })).newPage();
  await plain.goto(base);
  assert.match(await plain.innerText("body"), /need JavaScript/);
  await plain.close();

  // The page around the model, with a stand-in worker that answers as the test tells it to.
  const open = async () => {
    const p = await browser.newPage();
    await p.route("**/recognize.js", (r) =>
      r.fulfill({
        contentType: "application/javascript",
        body: "self.onmessage=()=>{};new BroadcastChannel('test').onmessage=e=>postMessage(e.data);",
      }),
    );
    await p.goto(base + "#media");
    await p.evaluate(() => {
      window.channel = new BroadcastChannel("test");
    });
    return p;
  };
  const wav = (() => {
    const b = Buffer.alloc(44 + 32000);
    b.write("RIFF");
    b.writeUInt32LE(36 + 32000, 4);
    b.write("WAVEfmt ", 8);
    b.writeUInt32LE(16, 16);
    b.writeUInt16LE(1, 20);
    b.writeUInt16LE(1, 22);
    b.writeUInt32LE(16000, 24);
    b.writeUInt32LE(32000, 28);
    b.writeUInt16LE(2, 32);
    b.writeUInt16LE(16, 34);
    b.write("data", 36);
    b.writeUInt32LE(32000, 40);
    return b;
  })();
  const begin = async (p, files) => {
    await p.setInputFiles("#media", files);
    await p.check("#consent");
    await p.click("#start");
    await p.waitForFunction(() => document.querySelector("#items").textContent.includes("Processing"));
    await p.waitForTimeout(300);
  };
  const say = (p, data) => p.evaluate((d) => window.channel.postMessage(d), data);

  const slow = await open();
  await slow.clock.install();
  await begin(slow, { name: "a.wav", mimeType: "audio/wav", buffer: wav });
  for (let minute = 0; minute < 12; minute += 2) {
    await slow.clock.fastForward(120000);
    await say(slow, { message: "Downloading " + minute, value: minute / 12 });
    await slow.waitForFunction(
      (m) => document.querySelector("#status").textContent === "Downloading " + m,
      minute,
    );
  }
  assert(await slow.isEnabled("#cancel"), "a slow download continues while it makes progress");
  await slow.clock.fastForward(181000);
  await slow.waitForSelector("#cancel:disabled");
  assert.match(await slow.innerText("#items"), /without progress/);
  assert.match(await slow.innerText("#status"), /No transcript was made/);
  await slow.close();

  const names = await open();
  await begin(names, {
    name: "<img src=x onerror=window.pwned=1>\u202Egnp.wav",
    mimeType: "audio/wav",
    buffer: wav,
  });
  await say(names, {
    text: "<b>Bonjour</b>\nle monde",
    device: "wasm",
    languages: ["fr"],
    notes: [
      { from: 25, to: 61, kind: "silence" },
      { from: 61, to: 80, kind: "repeats" },
    ],
  });
  await names.waitForSelector("#cancel:disabled");
  const shown = await names.innerText("#items");
  assert.match(shown, /French · CPU/);
  assert.match(shown, /0:25 to 1:01: no speech/);
  assert.match(shown, /1:01 to 1:20: the model got stuck/);
  assert((await names.inputValue(".entry textarea")).includes("<b>Bonjour</b>"));
  await names.fill(".entry textarea", "edited le monde");
  assert.equal(
    await names.evaluate(() => window.pwned ?? document.querySelectorAll("#items img,#items b").length),
    0,
  );
  assert.match(await names.innerText("#status"), /Finished · 1 draft$/);
  await names.evaluate(() =>
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText: async (text) => (window.copied = text) },
    }),
  );
  await names.getByText("Copy text").click();
  assert.equal(await names.evaluate(() => window.copied), "edited le monde");
  const [txt] = await Promise.all([names.waitForEvent("download"), names.click(".entry button")]);
  const saved = fs.readFileSync(await txt.path(), "utf8");
  assert.match(
    saved,
    /Needs review\.\r\nSource: <img src=x onerror=window\.pwned=1> gnp\.wav\r\nLanguage: French\r\n\r\n0:25/,
  );
  assert(!/[^\r]\n/.test(saved));
  const [zip] = await Promise.all([names.waitForEvent("download"), names.click("#zip")]);
  const bytes = fs.readFileSync(await zip.path());
  fs.writeFileSync(out + "edited.zip", bytes);
  assert(
    bytes.includes("Transcript-01.txt") &&
      bytes.includes(Buffer.from(saved)) &&
      saved.endsWith("edited le monde") &&
      bytes.readUInt32LE(0) === 0x04034b50,
  );
  await names.click("#start");
  await names.click("#cancel");
  assert.match(await names.innerText("#status"), /Cancelled/);
  assert.equal(await names.inputValue(".entry textarea"), "edited le monde");
  await names.close();

  // Exercise the actual worker's rejection of an invalid model before inference.
  const bad = await browser.newPage();
  await bad.route("https://huggingface.co/**", (r) =>
    r.fulfill({ body: "invalid", headers: { "Access-Control-Allow-Origin": "*" } }),
  );
  await bad.goto(base + "#media");
  await bad.locator(".drop").evaluate(
    (drop, data) => {
      const dt = new DataTransfer();
      dt.items.add(new File([new Uint8Array(data)], "sample.wav", { type: "audio/wav" }));
      drop.dispatchEvent(new DragEvent("drop", { dataTransfer: dt, bubbles: true, cancelable: true }));
    },
    [...wav],
  );
  await bad.selectOption("#lang", "fr");
  await bad.check("#consent");
  await bad.click("#start");
  await bad.waitForSelector("#cancel:disabled");
  assert.match(await bad.innerText("#items"), /integrity check failed/);
  assert(await bad.isDisabled("#zip"));
  assert(await bad.isEnabled("#start"));
  await bad.close();

  // A recording made in the browser has no stated length.
  const voice = await open();
  const webm = await voice.evaluate(async () => {
    const c = new AudioContext(),
      o = c.createOscillator(),
      d = c.createMediaStreamDestination();
    o.connect(d);
    o.start();
    const m = new MediaRecorder(d.stream),
      parts = [];
    m.ondataavailable = (e) => parts.push(e.data);
    m.start(200);
    await new Promise((r) => setTimeout(r, 1200));
    m.stop();
    await new Promise((r) => (m.onstop = r));
    return [...new Uint8Array(await new Blob(parts).arrayBuffer())];
  });
  await begin(voice, { name: "note.webm", mimeType: "audio/webm", buffer: Buffer.from(webm) });
  await voice.close();
  console.log("Website browser tests passed");
});
