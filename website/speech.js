// Preparation and checks around the recognition model. No browser features, so Node can test them.
export const RATE = 16000;

// Whisper reads 30 seconds at a time. Cut in the quietest fifth of a second between 18 and 28 seconds.
export function split(samples) {
  const ranges = [], frame = RATE / 5, step = RATE / 20;
  let start = 0;
  while (samples.length - start > 28 * RATE) {
    let quietest = Infinity, cut = start + 28 * RATE;
    for (let at = start + 18 * RATE; at + frame <= start + 28 * RATE; at += step) {
      let energy = 0;
      for (let i = at; i < at + frame; i++) energy += samples[i] * samples[i];
      if (energy < quietest) { quietest = energy; cut = at + frame / 2; }
    }
    ranges.push([start, cut]);
    start = cut;
  }
  ranges.push([start, samples.length]);
  return ranges;
}
// A copy at an even level. Quiet recordings are otherwise misheard more often.
export function level(part) {
  let peak = 0;
  for (const s of part) peak = Math.max(peak, Math.abs(s));
  return peak > 0.001 ? part.map(s => s * 0.6 / peak) : null;
}
// The same one to eight words at least four times in a row: the model is stuck, not the speaker.
export function repeats(text) {
  const words = text.toLowerCase().split(/\s+/);
  for (let size = 1; size <= 8; size++) {
    for (let i = size, run = 0; i < words.length; i++) {
      run = words[i] === words[i - size] ? run + 1 : 0;
      if (run >= size * 3) return true;
    }
  }
  return false;
}
