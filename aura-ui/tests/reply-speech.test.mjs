import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { playChunksInOrder, speechChunks } from "../src/voice/replySpeech.ts";

test("complete Turkish content keeps its tail and reaches playback in order", async () => {
  const full = Array.from({length: 300}, (_, i) => `Türkçe bölüm ${i} doğru sıradadır.`).join(" ");
  const chunks = speechChunks(full, 420);
  assert.equal(chunks.join(" "), full);
  const order = [];
  let running = 0;
  await playChunksInOrder(chunks, () => true, async text => {
    assert.equal(running++, 0);
    await Promise.resolve();
    order.push(text);
    running--;
  });
  assert.deepEqual(order, chunks);
});
test("cancellation and synthesis failure do not play later chunks", async () => {
  const played = [];
  await playChunksInOrder(["İlk", "İkinci"], () => played.length === 0, async chunk => { played.push(chunk); });
  assert.deepEqual(played, ["İlk"]);
  await assert.rejects(playChunksInOrder(["İlk", "İkinci"], () => true, async chunk => {
    assert.equal(chunk, "İlk");
    throw new Error("fixture synthesis failed");
  }), /fixture synthesis failed/);
});
test("a speech-only failure never changes the written history", () => {
  const source = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const handler = /if \(status === "speech-error"\) \{([\s\S]*?)\n    \}/u.exec(source);
  assert.ok(handler);
  assert.match(handler[1], /setStreamNotice/);
  assert.doesNotMatch(handler[1], /setChatHistory|setLlmOffline|setError/);
});
