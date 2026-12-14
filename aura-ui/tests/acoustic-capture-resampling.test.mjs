import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

const worklet = readFileSync(new URL("../public/aura-pcm-worklet.js", import.meta.url), "utf8");

function capture(rate, hz) {
  const pcm = [];
  let processor;
  runInNewContext(worklet, {
    sampleRate: rate,
    AudioWorkletProcessor: class {
      port = { postMessage: (buffer, transfer) => {
        assert.equal(transfer[0], buffer);
        assert.equal(buffer.byteLength, 6400);
        pcm.push(...new Float32Array(buffer));
      } };
    },
    registerProcessor: (name, implementation) => {
      assert.equal(name, "aura-pcm-processor");
      processor = new implementation();
    },
  });
  const frames = Math.round(rate * 1.01);
  const sizes = [127, 128, 113, 256, 39];
  for (let offset = 0, index = 0; offset < frames; index++) {
    const input = new Float32Array(Math.min(sizes[index % sizes.length], frames - offset));
    for (let n = 0; n < input.length; n++) input[n] = Math.sin(2 * Math.PI * hz * (offset + n) / rate);
    processor.process([[input]]);
    offset += input.length;
  }
  assert.equal(pcm.length, 16000, "ten packets over one second with only fixed filter lookahead");
  return pcm;
}

const rms = (pcm) => Math.sqrt(pcm.slice(1024).reduce((sum, value) => sum + value ** 2, 0) / (pcm.length - 1024));

test("native 16 kHz remains verbatim and higher device rates produce stable 16 kHz packets", () => {
  const pcm = capture(16000, 1000);
  assert.deepEqual(pcm.slice(0, 256), Array.from({ length: 256 }, (_, n) => Math.fround(Math.sin(2 * Math.PI * 1000 * n / 16000))));
  for (const rate of [44100, 48000, 96000]) {
    const resampled = capture(rate, 1000);
    const error = resampled.slice(1024).map((value, n) => value - pcm[n + 1024]);
    assert.ok(Math.sqrt(error.reduce((sum, value) => sum + value ** 2, 0) / error.length) < 0.003);
    assert.ok(rms(capture(rate, 10000)) < 0.002, "10 kHz is not aliased into the speech band");
  }
});
