import test from "node:test";
import assert from "node:assert/strict";
import { initialOcrImageRegion, localPngSize, readLocalOcrImage } from "../src/vision/localOcrImage.ts";
import { copyWindowOcrRegion } from "../src/vision/encodeWindowOcr.ts";

function header(width, height) {
  const b = Buffer.alloc(33);
  b.writeUInt32BE(0x89504e47, 0);
  b.writeUInt32BE(0x0d0a1a0a, 4);
  b.writeUInt32BE(13, 8);
  b.write("IHDR", 12);
  b.writeUInt32BE(width, 16);
  b.writeUInt32BE(height, 20);
  return b.buffer.slice(b.byteOffset, b.byteOffset + b.byteLength);
}

test("pre-decode PNG gate rejects nonimages and excessive decoded allocations", async () => {
  assert.deepEqual(localPngSize(header(3840, 2160)), { width: 3840, height: 2160 });
  for (const [w, h] of [[0, 40], [4097, 40], [4096, 4096], [1<<30, 2]]) {
    assert.throws(() => localPngSize(header(w, h)), /PNG boyutu/);
  }
  assert.throws(() => localPngSize(new ArrayBuffer(33)), /Geçerli bir PNG/);
  const signal = new AbortController().signal;
  await assert.rejects(readLocalOcrImage(new File(["x".repeat(90)], "html.png", { type: "image/png" }), signal), /Geçerli bir PNG/);
  await assert.rejects(readLocalOcrImage(new File(["x".repeat(90)], "incorrect.png", { type: "text/html" }), signal), /8 MB/);
  await assert.rejects(readLocalOcrImage(new File([header(4096, 4096), new Uint8Array(64)], "huge.png"), signal), /PNG boyutu/);
  await assert.rejects(readLocalOcrImage(new File([], "ignored.png"), AbortSignal.abort()), { name: "AbortError" });
});

test("crop preserves native selected pixels beyond column 1280 and refuses overlarge output", () => {
  const width = 1960, height = 2;
  const data = new Uint8ClampedArray(width * height * 4);
  data.set([1, 2, 3, 255, 7, 8, 9, 255], 1500 * 4);
  data.set([9, 8, 7, 255], (width + 1500) * 4);
  const region = { x: 1500, y: 0, width: 1, height: 2 };
  assert.deepEqual([...copyWindowOcrRegion({ width, height, data }, region)], [1, 2, 3, 255, 9, 8, 7, 255]);
  assert.deepEqual(initialOcrImageRegion(3840, 2160), { x: 0, y: 0, width: 1280, height: 1280 });
  assert.throws(() => copyWindowOcrRegion({ width, height, data }, { x: 0, y: 0, width: 1281, height: 2 }));
});
