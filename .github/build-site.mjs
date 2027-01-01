import { readFileSync, copyFileSync, mkdirSync, readdirSync, lstatSync } from "node:fs";
import { join } from "node:path";
import assert from "node:assert/strict";
import { Script } from "node:vm";

const files = ["index.html", "site.css", "demo.js", "logo.svg", "batch.png", "settings.png"];
const html = readFileSync("website/index.html", "utf8");
const ids = [...html.matchAll(/ id="([^"]+)"/g)].map(m => m[1]);
assert.equal(new Set(ids).size, ids.length);
for (const [, link] of html.matchAll(/(?:href|src)="([^"]+)"/g)) {
  if (link.startsWith("#")) assert(ids.includes(link.slice(1)), link);
  else assert(files.includes(link) || link.startsWith("https://github.com/maxime35510/TranscribAll"), link);
}
const js = readFileSync("website/demo.js", "utf8");
new Script(js);
for (const [, id] of js.matchAll(/\$\("([^"]+)"\)/g)) assert(ids.includes(id), id);
assert(html.includes("connect-src 'none'"));
assert(!/fetch\(|XMLHttpRequest|WebSocket|sendBeacon|innerHTML/.test(js));
mkdirSync("_site", {recursive:true});
for (const file of files) {
  const path = join("website",file);
  assert(lstatSync(path).isFile());
  copyFileSync(path, join("_site",file));
}
assert.deepEqual(readdirSync("_site").sort(), files.sort());
console.log("Checked markup links and demo bindings. Built six static assets.");
