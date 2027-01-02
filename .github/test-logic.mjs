// Website logic without a browser: node .github/test-logic.mjs
import assert from "node:assert/strict";
import {checkLinks, videoId, linksFromCsv} from "../website/links.js";
import {RATE, split, level, repeats} from "../website/speech.js";

// The Windows app accepts every one of these (backend/transcriball/urls.py).
const id = "abcdefghijk";
for (const link of [`https://www.youtube.com/watch?v=${id}`, `youtu.be/${id}?t=3`, `http://m.youtube.com/watch?v=${id}&list=PLx`,
  `https://www.youtube.com/shorts/${id}?feature=share`, `https://www.youtube-nocookie.com/embed/${id}`, `<https://youtu.be/${id}>`,
  `"https://youtu.be/${id}"`, `https://WWW.YOUTUBE.COM/watch?v=${id}`, `https://youtube.com:443/live/${id}`]) assert.equal(videoId(link), id, link);
for (const link of ["javascript:alert(1)", `https://youtube.com.evil.test/watch?v=${id}`, `https://evil.test/youtu.be/${id}`,
  `https://user:pw@youtube.com/watch?v=${id}`, `https://youtube.com:8443/watch?v=${id}`, "https://www.youtube.com/@someone",
  "https://www.youtube.com/playlist?list=PLabcdefghijk", "https://youtu.be/short", id]) assert.equal(videoId(link), undefined, link);
assert.deepEqual(checkLinks(`# note\n\nhttps://youtu.be/${id} https://youtu.be/bbbbbbbbbbb\r\nhttps://youtu.be/${id},\n1. nonsense\nhttps://youtube.com/watch?v=${id}`),
  {ids:[id, "bbbbbbbbbbb"], duplicates:1, invalid:[4, 5]});

// Every sample is used once, no part is longer than the model can hear, and cuts fall in the pause.
const tone = new Float32Array(95 * RATE).map((_, i) => Math.sin(i / 5) * 0.2);
tone.fill(0, 24 * RATE, 24.5 * RATE);
const parts = split(tone);
assert(parts[0][1] > 24 * RATE && parts[0][1] < 24.5 * RATE, "the first cut is in the pause");
assert.equal(parts[0][0], 0);
assert.equal(parts.at(-1)[1], tone.length);
parts.forEach(([from, to], i) => { assert(to - from <= 28 * RATE); if (i) assert.equal(from, parts[i - 1][1]); });
assert.deepEqual(split(new Float32Array(100)), [[0, 100]]);
assert.equal(level(new Float32Array(1000)), null);
assert(Math.abs(Math.max(...level(Float32Array.of(0.01, -0.02))) - 0.3) < 1e-6);
assert(Math.abs(Math.min(...level(Float32Array.of(0.01, -0.02))) + 0.6) < 1e-6);

// Loops seen with the first model, and ordinary speech that repeats itself.
assert(repeats("Bien " + "très ".repeat(60)));
assert(repeats("I'm going to start with the sample. ".repeat(5)));
for (const text of ["", "very very very good", "No, no, no. I said no.", "the cat and the dog and the bird and the fish", "Row, row, row your boat, gently down the stream"])
  assert(!repeats(text), text);


assert.deepEqual(checkLinks(linksFromCsv('title,url\n"Interview, part 1","https://youtu.be/abcdefghijk?t=10"\nother;https://youtube.com/shorts/abcdefghijk\n"two\nlines",https://evil.test/abc')),
 {ids:[id],duplicates:1,invalid:[3]})
assert.throws(()=>linksFromCsv('title,"broken'))
assert.throws(()=>linksFromCsv('title,author'))
console.log("Website logic passed.");
