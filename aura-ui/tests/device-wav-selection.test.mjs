import { test } from "node:test";
import assert from "node:assert/strict";
import { trimWav, validSelection, validWav } from "../src/voice/deviceWavSelection.ts";

function fixture(ms = 1500) {
  const size = ms * 32;
  const bytes = Buffer.alloc(44 + size);
  bytes.write("RIFF");
  bytes.writeUInt32LE(size + 36, 4);
  bytes.write("WAVEfmt ", 8);
  bytes.writeUInt32LE(16, 16);
  bytes.writeUInt16LE(1, 20);
  bytes.writeUInt16LE(1, 22);
  bytes.writeUInt32LE(16000, 24);
  bytes.writeUInt32LE(32000, 28);
  bytes.writeUInt16LE(2, 32);
  bytes.writeUInt16LE(16, 34);
  bytes.write("data", 36);
  bytes.writeUInt32LE(size, 40);
  for (let i = 44; i < bytes.length; i++) bytes[i] = i % 251;
  return { bytes, file: new File([bytes], "test.wav", { type: "audio/wav" }) };
}

test("selection sends exact chosen samples and a canonical bounded header", async () => {
  const { bytes, file } = fixture();
  const clipped = await trimWav(file, 233, 1019);
  assert.equal(await validWav(clipped), true);
  const output = Buffer.from(await clipped.arrayBuffer());
  assert.equal(output.length, 44 + (1019 - 233) * 32);
  assert.deepEqual(output.subarray(44), bytes.subarray(44 + 233 * 32, 44 + 1019 * 32));
  assert.equal(bytes.readUInt32LE(40), 1500 * 32);
});

test("rejects unchanged, tiny, nonintegral and outside intervals", async () => {
  const { file } = fixture();
  for (const [from, to] of [[0, 1500], [1, 1500], [200, 499], [100.5, 800], [-1, 900], [200, 1501], [800, 100]]) {
    assert.equal(validSelection(file, from, to), false);
    await assert.rejects(trimWav(file, from, to));
  }
});

test("invalid header and unsupported WAV length cannot turn into a retry upload", async () => {
  const { bytes } = fixture();
  bytes.writeUInt32LE(44100, 24);
  await assert.rejects(trimWav(new File([bytes], "other.wav"), 200, 1100));
  const oversized = fixture(15001).file;
  await assert.rejects(trimWav(oversized, 200, 1100));
});
