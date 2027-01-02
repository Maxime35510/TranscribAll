// Small, uncompressed UTF-8 ZIP. Only generated indices become paths.
export function archive(files) {
  const encode = (text) => new TextEncoder().encode(text);
  const u16 = (n) => [n & 255, (n >>> 8) & 255];
  const u32 = (n) => [...u16(n), ...u16(n >>> 16)];
  const data = [],
    directory = [];
  let offset = 0;
  for (const [name, text] of files) {
    const filename = encode(name),
      bytes = encode(text);
    let crc = -1;
    for (const byte of bytes) {
      crc ^= byte;
      for (let k = 0; k < 8; k++) crc = (crc >>> 1) ^ (crc & 1 ? 0xedb88320 : 0);
    }
    const common = [
      20,
      0,
      0,
      8,
      0,
      0,
      0,
      0,
      33,
      0,
      ...u32(~crc),
      ...u32(bytes.length),
      ...u32(bytes.length),
      ...u16(filename.length),
      0,
      0,
    ];
    directory.push(80, 75, 1, 2, 20, 0, ...common, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, ...u32(offset), ...filename);
    const header = new Uint8Array([80, 75, 3, 4, ...common, ...filename]);
    data.push(header, bytes);
    offset += header.length + bytes.length;
  }
  const end = [
    80,
    75,
    5,
    6,
    0,
    0,
    0,
    0,
    ...u16(files.length),
    ...u16(files.length),
    ...u32(directory.length),
    ...u32(offset),
    0,
    0,
  ];
  return new Blob([...data, new Uint8Array([...directory, ...end])], { type: "application/zip" });
}

function inspect(file, signal) {
  return new Promise((resolve, reject) => {
    const media = document.createElement("video"),
      url = URL.createObjectURL(file);
    const timer = setTimeout(() => done("This file took too long to open."), 15000);
    const cancel = () => done("Cancelled");
    function done(problem) {
      clearTimeout(timer);
      signal.removeEventListener("abort", cancel);
      media.onloadedmetadata = media.ondurationchange = media.onerror = null;
      media.removeAttribute("src");
      URL.revokeObjectURL(url);
      if (problem) reject(Error(problem));
      else resolve();
    }
    function measure() {
      // Recordings made in a browser have no length until the player has looked for the end.
      if (media.duration === Infinity) media.currentTime = Number.MAX_SAFE_INTEGER;
      else if (!(media.duration > 0)) done("This file has no playable audio.");
      else
        done(media.duration > 180 ? "This recording is longer than three minutes. Use a shorter clip." : "");
    }
    media.preload = "metadata";
    media.onloadedmetadata = () => {
      media.ondurationchange = measure;
      measure();
    };
    media.onerror = () => done("This browser cannot open the file. Try WAV or MP3.");
    signal.addEventListener("abort", cancel, { once: true });
    media.src = url;
  });
}
export async function decode(file, signal) {
  if (!file.size || file.size > 25000000) throw Error("Choose a nonempty file up to 25 MB.");
  await inspect(file, signal);
  signal.throwIfAborted();
  const context = new OfflineAudioContext(1, 16000, 16000);
  const buffer = await context.decodeAudioData(await file.arrayBuffer());
  if (buffer.duration > 180) throw Error("Recording exceeds three minutes.");
  const pcm = new Float32Array(buffer.length);
  for (let n = 0; n < buffer.numberOfChannels; n++) {
    const channel = buffer.getChannelData(n);
    for (let i = 0; i < pcm.length; i++) pcm[i] += channel[i] / buffer.numberOfChannels;
  }
  return pcm;
}
export function recognize(run, samples, language, device, report, cache) {
  return new Promise((resolve, reject) => {
    const signal = run.abort.signal;
    const worker = (run.worker ??= new Worker(new URL("recognize.js", document.baseURI), { type: "module" }));
    // Every message from the worker is progress. Only a worker that has gone quiet is stopped.
    let timer;
    const wait = () => {
      clearTimeout(timer);
      timer = setTimeout(
        () =>
          fail(
            "Stopped after three minutes without progress. Close other tabs, try CPU mode or try a shorter clip.",
          ),
        180000,
      );
    };
    wait();
    const cancel = () => fail("Cancelled");
    function clean() {
      clearTimeout(timer);
      signal.removeEventListener("abort", cancel);
    }
    function fail(reason) {
      clean();
      worker.terminate();
      run.worker = null;
      reject(Error(reason));
    }
    signal.addEventListener("abort", cancel, { once: true });
    worker.onerror = (e) => {
      e.preventDefault();
      fail("Runtime unavailable. Check memory and browser support, or try CPU mode.");
    };
    worker.onmessage = ({ data }) => {
      if (signal.aborted) return;
      wait();
      if (data.error) return fail(data.error);
      if ("saved" in data)
        cache(
          data.saved ? "Model verified and cached." : "Storage unavailable. Model is in memory for this run.",
        );
      if (data.message) report(data.message, data.value);
      if ("text" in data) {
        clean();
        resolve(data);
      }
    };
    worker.postMessage({ samples, language, device }, [samples.buffer]);
  });
}
const names = new Intl.DisplayNames("en", { type: "language" });
export function languageName(code) {
  try {
    return names.of(code);
  } catch {
    return code;
  }
}
const clock = (seconds) => Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0");
export function describe({ from, to, kind, heard }) {
  const range = clock(from) + " to " + clock(to);
  if (kind === "silence") return range + ": no speech was recognized, so nothing was written.";
  if (kind === "repeats") return range + ": the model got stuck repeating words. Check this passage closely.";
  return range + ": this sounds like " + languageName(heard) + ", not the language you chose.";
}
