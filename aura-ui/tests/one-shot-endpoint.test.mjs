import { test } from "node:test";
import assert from "node:assert/strict";
import { oneShotEndpoint } from "../src/voice/oneShotEndpoint.ts";

const packet = (peak, offset = 0) => Float32Array.from({ length: 1600 },
  (_, i) => offset + peak * Math.sin(i * Math.PI / 20));
const voice = packet(0.055), silence = packet(0), noise = packet(0.006);
const feed = (e, source, times) => Array.from({ length: times }, () => e.observe(source));

test("an explicit local endpoint waits for sustained sound then nine consecutive quiet frames", () => {
  const end = oneShotEndpoint();
  assert.ok(feed(end, silence, 8).every(x => x === null));
  assert.ok(feed(end, voice, 2).every(x => x === null));
  assert.equal(end.heard(), false);
  assert.equal(end.observe(voice), null);
  assert.equal(end.heard(), true);
  assert.ok(feed(end, noise, 8).every(x => x === null));
  assert.equal(end.observe(voice), null);
  assert.ok(feed(end, silence, 8).every(x => x === null));
  assert.equal(end.observe(silence), "silence");
  assert.equal(end.observe(voice), "silence");
});

test("offset and brief sounds are not accepted; six seconds of no input terminate without recording", () => {
  const end = oneShotEndpoint();
  const dc = packet(0.001, 0.6);
  assert.ok(feed(end, dc, 50).every(x => x === null));
  for (let i = 0; i < 4; i++) {
    assert.equal(end.observe(voice), null);
    assert.equal(end.observe(silence), null);
  }
  assert.equal(end.observe(voice), null);
  assert.equal(end.observe(voice), "no-input");
  assert.equal(end.heard(), false);
});

test("nonfinite audio becomes silence; detector state is not shared across recordings", () => {
  const end = oneShotEndpoint(), another = oneShotEndpoint();
  feed(end, voice, 3);
  assert.equal(end.heard(), true);
  assert.equal(another.heard(), false);
  assert.equal(feed(end, packet(0, Infinity), 9).at(-1), "silence");
});
