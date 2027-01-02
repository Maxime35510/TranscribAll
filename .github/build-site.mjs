// Run after Vite. Copy the isolated worker verbatim to keep runtime imports relative.
import { readFileSync, copyFileSync, mkdirSync, readdirSync, lstatSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

const runtime = [
  "transformers.min.js",
  "transformers-license.txt",
  "onnx-LICENSE.txt",
  "onnx-ThirdPartyNotices.txt",
  "ort-wasm-simd-threaded.asyncify.mjs",
  "ort-wasm-simd-threaded.asyncify.wasm",
];
assert.deepEqual(
  readdirSync("output/runtime").sort(),
  runtime.sort(),
  "Run python .github/browser-runtime.py first",
);
assert.deepEqual(readdirSync("_site").sort(), ["assets", "index.html"]);
const size = /runtimeSize = (\d+)/.exec(readFileSync("website/model.js", "utf8"))[1];
assert.equal(lstatSync("output/runtime/ort-wasm-simd-threaded.asyncify.wasm").size, Number(size));
const html = readFileSync("_site/index.html", "utf8");
for (const [, link] of html.matchAll(/(?:href|src)="([^"]+)"/g)) {
  if (link.startsWith("https://")) continue;
  assert(link.startsWith("/TranscribAll/"), link);
  if (!link.endsWith("/logo.svg")) assert(lstatSync(link.replace("/TranscribAll/", "_site/")).isFile());
}
assert(html.includes("frame-src 'none'") && html.includes("connect-src 'self'"));
const files = [
  "model.js",
  "recognize.js",
  "speech.js",
  "logo.svg",
  "batch.png",
  "settings.png",
  "social.png",
  "sitemap.xml",
];
for (const file of files.filter((f) => f.endsWith(".js"))) {
  execFileSync(process.execPath, ["--input-type=module", "--check"], {
    input: readFileSync("website/" + file),
  });
}
for (const file of [
  ...files.filter((f) => f.endsWith(".js")),
  "links.js",
  "engine.js",
  ...readdirSync("website/src").map((n) => "src/" + n),
]) {
  const code = readFileSync("website/" + file, "utf8");
  assert(
    !/XMLHttpRequest|WebSocket|sendBeacon|innerHTML|dangerouslySetInnerHTML|TranscribAll-Setup.exe/.test(
      code,
    ),
  );
  if (file !== "recognize.js") assert(!code.includes("fetch("));
}
mkdirSync("_site/runtime");
for (const file of [...files, ...runtime.map((f) => "runtime/" + f)]) {
  const path = join(file.startsWith("runtime/") ? "output" : "website", file);
  assert(lstatSync(path).isFile());
  copyFileSync(path, join("_site", file));
}
const licenses = [
  "react",
  "react-dom",
  "scheduler",
  "lucide-react",
  "tailwindcss",
  "@fontsource-variable/inter",
];
writeFileSync(
  "_site/licenses.txt",
  licenses
    .map((name) => name + "\n" + readFileSync("website/node_modules/" + name + "/LICENSE", "utf8"))
    .join("\n\n"),
);
console.log("Verified Pages paths, runtime allowlist and licenses.");
