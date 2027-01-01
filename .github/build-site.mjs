import { readFileSync, copyFileSync, mkdirSync, readdirSync, lstatSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";

const files = ["index.html", "site.css", "demo.js", "model.js", "recognize.js", "speech.js", "links.js", "logo.svg", "batch.png",
  "settings.png", "social.png", "sitemap.xml"];
const runtime = ["transformers.min.js","transformers-license.txt","onnx-LICENSE.txt","onnx-ThirdPartyNotices.txt",
  "ort-wasm-simd-threaded.asyncify.mjs","ort-wasm-simd-threaded.asyncify.wasm"];
assert.deepEqual(readdirSync("_site/runtime").sort(),runtime.sort(),"Run python .github/browser-runtime.py first");
for (const file of runtime) assert(lstatSync(join("_site/runtime",file)).isFile());
const size = /runtimeSize = (\d+)/.exec(readFileSync("website/model.js","utf8"))[1];
assert.equal(lstatSync("_site/runtime/ort-wasm-simd-threaded.asyncify.wasm").size, Number(size), "Update runtimeSize in website/model.js");
const html = readFileSync("website/index.html", "utf8");
const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
assert.equal(new Set(ids).size, ids.length);
for (const [, link] of html.matchAll(/(?:href|src)="([^"]+)"/g)) {
  if (link.startsWith("#")) assert(ids.includes(link.slice(1)), link);
  else assert(files.includes(link) || runtime.some(f=>link==="runtime/"+f) || link.startsWith("https://"), link);
}
for (const file of files.filter(f=>f.endsWith(".js"))) {
  const js = readFileSync("website/"+file,"utf8");
  execFileSync(process.execPath,["--input-type=module","--check"],{input:js});
  for (const [, id] of js.matchAll(/\$\("([^"]+)"\)/g)) assert(ids.includes(id), id);
  assert(!/XMLHttpRequest|WebSocket|sendBeacon|innerHTML/.test(js));
  if (file !== "recognize.js") assert(!js.includes("fetch("));
}
assert(html.includes("frame-src 'none'") && html.includes("connect-src 'self'"));
assert(!html.includes("TranscribAll-Setup.exe"));
mkdirSync("_site", {recursive:true});
for (const file of files) {
  const path = join("website",file);
  assert(lstatSync(path).isFile());
  copyFileSync(path, join("_site",file));
}
assert.deepEqual(readdirSync("_site").sort(), [...files,"runtime"].sort());
console.log("Validated website links, runtime allowlist and scripts.");
