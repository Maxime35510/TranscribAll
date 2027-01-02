import {env, pipeline, Tensor, TextStreamer} from "./runtime/transformers.min.js";
import {model, revision, prefix, cacheName, files, total, runtimeSize} from "./model.js";
import {RATE, split, level, repeats} from "./speech.js";

// Only these seven public assets can be resolved by the inference library.
const assets = new Map();
const everything = total + runtimeSize;
const STALLED = 60000;  // a download that sends nothing for this long has failed; a slow one may continue
let loaded = 0, prepared = false;
const status = (message, value) => postMessage({message, value});

async function verify(buffer, size, expected) {
  if (buffer.byteLength !== size) return false;
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest), n => n.toString(16).padStart(2, "0")).join("") === expected;
}
async function download(url, size, options) {
  const stop = new AbortController();
  let timer = setTimeout(() => stop.abort(), STALLED);
  try {
    const response = await fetch(url, {...options, signal:stop.signal});
    if (!response.ok || !response.body) throw Error("download");
    const reader = response.body.getReader();
    const bytes = new Uint8Array(size);
    let offset = 0, last = 0;
    for (;;) {
      const {done, value} = await reader.read();
      if (done) break;
      clearTimeout(timer);
      timer = setTimeout(() => stop.abort(), STALLED);
      if (offset + value.length > size) throw Error("integrity");
      bytes.set(value, offset);
      offset += value.length;
      if (offset - last > 128000) {
        status("Downloading · " + ((loaded + offset) / 1e6).toFixed(0) + " of " + (everything / 1e6).toFixed(0) + " MB",
          (loaded + offset) / everything);
        last = offset;
      }
    }
    if (offset !== size) throw Error("integrity");
    return bytes;
  } finally { clearTimeout(timer); }
}
async function prepare() {
  let cache, saved = true;
  try { cache = await caches.open(cacheName); } catch { saved = false; }
  for (const [name, [size, hash]] of Object.entries(files)) {
    const url = prefix + name;
    let bytes = await cache?.match(url).then(r => r?.arrayBuffer()).catch(() => null);
    if (!bytes || !await verify(bytes, size, hash)) {
      await cache?.delete(url).catch(() => {});
      bytes = await download(url, size, {credentials:"omit", referrerPolicy:"no-referrer", cache:"no-store"});
      if (!await verify(bytes, size, hash)) throw Error("integrity");
      try { await cache?.put(url, new Response(bytes)); } catch { saved = false; }
    }
    loaded += size;
    assets.set(url, bytes);
    status("Checking the model · " + (loaded / 1e6).toFixed(0) + " of " + (everything / 1e6).toFixed(0) + " MB", loaded / everything);
  }
  const wasm = new URL("./runtime/ort-wasm-simd-threaded.asyncify.wasm", location.href).href;
  env.backends.onnx.wasm.wasmBinary = (await download(wasm, runtimeSize, {credentials:"omit"})).buffer;
  status("Model and runtime ready", 1);
  prepared = true;
  postMessage({saved});
}
env.useBrowserCache = false;
env.allowLocalModels = false;
env.useWasmCache = false;
env.fetch = async url => {
  const bytes = assets.get(String(url));
  return bytes ? new Response(bytes, {headers:{"Content-Length": String(bytes.byteLength)}}) :
    new Response(null, {status:404});
};
env.backends.onnx.wasm.numThreads = 1;
env.backends.onnx.wasm.wasmPaths = {
  wasm: new URL("./runtime/ort-wasm-simd-threaded.asyncify.wasm", location.href).href,
  mjs: new URL("./runtime/ort-wasm-simd-threaded.asyncify.mjs", location.href).href
};

let engine, device;
async function init(target) {
  device = target;
  status("Starting " + (device === "webgpu" ? "WebGPU" : "CPU") + "…", null);
  engine = await pipeline("automatic-speech-recognition", model, {device, dtype:"q8", revision});
}

// The model's own scores for the first token: which language, and whether anyone speaks at all.
async function listen(part) {
  const {input_features} = await engine.processor(part);
  const config = engine.model.generation_config;
  const first = new Tensor("int64", [BigInt(config.decoder_start_token_id)], [1, 1]);
  const scores = (await engine.model({input_features, decoder_input_ids:first})).logits.data;
  let top = -Infinity, sum = 0;
  for (const s of scores) top = Math.max(top, s);
  for (const s of scores) sum += Math.exp(s - top);
  const chance = id => Math.exp(scores[id] - top) / sum;
  const silence = config.no_timestamps_token_id - 1;  // <|nocaptions|>, "nobody is speaking"
  const [token, id] = Object.entries(config.lang_to_id).reduce((a, b) => scores[b[1]] > scores[a[1]] ? b : a);
  return {language:token.slice(2, -2), sure:chance(id), silence:chance(silence)};
}
async function recognize({samples, language}) {
  const parts = [], notes = [], languages = new Set(), ranges = split(samples);
  let previous;
  for (const [index, [start, end]] of ranges.entries()) {
    const label = (device === "webgpu" ? "WebGPU" : "CPU") + " · Part " + (index + 1) + " of " + ranges.length;
    status(label, start / samples.length);
    const range = {from:Math.floor(start / RATE), to:Math.ceil(end / RATE)};
    const part = level(samples.subarray(start, end));
    const heard = part && await listen(part);
    if (!heard || heard.silence > 0.5) { notes.push({...range, kind:"silence"}); status(label, end / samples.length); continue; }
    const spoken = language !== "auto" ? language : heard.sure > 0.5 || !previous ? heard.language : previous;
    previous = spoken;
    if (language !== "auto" && heard.language !== language && heard.sure > 0.8) notes.push({...range, kind:"language", heard:heard.language});
    languages.add(spoken);
    let tokens = 0;
    const transcribe = async extra => (await engine(part, {task:"transcribe", language:spoken, max_new_tokens:220,
      streamer:new TextStreamer(engine.tokenizer, {skip_prompt:true, skip_special_tokens:true, callback_function:()=>{},
        token_callback_function:()=>status(label + " · " + (++tokens) + " tokens", start / samples.length)}), ...extra})).text.trim();
    let text = await transcribe();
    if (repeats(text)) {
      text = await transcribe({no_repeat_ngram_size:3});
      notes.push({...range, kind:"repeats"});
    }
    if (text) parts.push(text);
    status(label, end / samples.length);
  }
  postMessage({text:parts.join("\n"), device, notes, languages:[...languages]});
}
self.onmessage = async ({data}) => {
  try {
    if (!prepared) await prepare();
    if (!engine && data.device === "webgpu" && navigator.gpu && await navigator.gpu.requestAdapter().catch(()=>null)) {
      try { await init("webgpu"); } catch { status("GPU unavailable. Switching to CPU…", null); }
    }
    if (!engine) await init("wasm");
    try { await recognize(data); }
    catch (e) {
      if (device !== "webgpu") throw e;
      await engine.dispose().catch(()=>{});
      await init("wasm");
      await recognize(data);
    }
  } catch (e) {
    const error = e.message === "integrity" ? "Model integrity check failed. Clear the cache and try again." :
      !prepared ? "Could not download the model. Check your connection and try again." :
      "Recognition failed. Close other tabs, try a shorter recording or try CPU mode.";
    postMessage({error});
  }
};
