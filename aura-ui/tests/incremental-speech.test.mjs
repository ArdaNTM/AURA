import test from "node:test";
import assert from "node:assert/strict";
import { IncrementalSpeechQueue } from "../src/voice/incrementalSpeech.ts";
import { playIncrementalSpeech } from "../src/voice/prefetchSpeech.ts";
const q = () => new IncrementalSpeechQueue(s => s.trim() ? [s.trim()] : []);

test("plain Turkish sentences flow early; terminal tail emerges once", async () => {
  const queue = q();
  const iterator = queue[Symbol.asyncIterator]();
  queue.push("İlk cümle tamam.");
  let flowed = false;
  const first = iterator.next().then(x => { flowed = true; return x; });
  await Promise.resolve();
  assert.equal(flowed, false);
  queue.push(" İ");
  assert.deepEqual(await first, { value: "İlk cümle tamam.", done: false });
  queue.push("kinci cümle yazılıyor.");
  queue.finish();
  assert.deepEqual(await iterator.next(), { value: "İkinci cümle yazılıyor.", done: false });
  assert.equal((await iterator.next()).done, true);
});

test("incomplete Markdown and URLs wait for full sanitization", async () => {
  const queue = q();
  const iterator = queue[Symbol.asyncIterator]();
  queue.push("[Bu bir etiket. ");
  let flowed = false;
  const first = iterator.next().then(x => { flowed = true; return x; });
  queue.push("Bir başlık](https://ornek.test). Son cümle.");
  await Promise.resolve();
  assert.equal(flowed, false);
  queue.finish();
  assert.equal((await first).value, "[Bu bir etiket. Bir başlık](https://ornek.test). Son cümle.");
});

test("active streaming playback drops unsaid text on abort", async () => {
  const queue = q();
  const abort = new AbortController();
  const spoken = [];
  const run = playIncrementalSpeech(queue,
    async (segment, signal) => {
      assert.equal(signal, abort.signal);
      return segment;
    }, async (segment, began) => {
      spoken.push(segment);
      began();
      abort.abort();
      queue.cancel();
    }, abort.signal, () => true);
  queue.push("İlk cümle. İkinci cümle. Üçüncü");
  await run;
  assert.deepEqual(spoken, ["İlk cümle."]);
});
