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

test("JPEG inspection reads SOF dimensions, keeps no EXIF, and rejects broken or unsupported frames", async () => {
  const { localJpegSize } = await import("../src/vision/localOcrImage.ts");
  function jpeg(marker, width, height, appLength = 6) {
    const b = Buffer.from([255,216,255,225,0,appLength,69,120,105,102,255,marker,0,11,8,
      height >> 8,height & 255,width >> 8,width & 255,1,1,0x11,0,255,218,0,8,1,1,0,0,63,0]);
    return b.buffer.slice(b.byteOffset,b.byteOffset + b.byteLength);
  }
  assert.deepEqual(localJpegSize(jpeg(0xc0, 1860, 140)), { width: 1860, height: 140 });
  assert.deepEqual(localJpegSize(jpeg(0xc2, 140, 1860)), { width: 140, height: 1860 });
  assert.throws(() => localJpegSize(jpeg(0xc1, 50, 50)), /JPEG/);
  assert.throws(() => localJpegSize(jpeg(0xc0, 4000, 4000)), /JPEG boyutu/);
  assert.throws(() => localJpegSize(jpeg(0xc0, 100, 100, 127)), /JPEG/);
  assert.throws(() => localJpegSize(jpeg(0xc0, 100, 100).slice(0, 24)), /JPEG/);
});

test("keeps local pages in picker order and bounds sessions before opening any page", async () => {
  const { selectLocalOcrPages } = await import("../src/vision/localOcrImage.ts");
  const png = { size: 60, type: "image/png" }, jpg = { size: 65, type: "image/jpeg" };
  assert.deepEqual(selectLocalOcrPages([jpg,png]), [jpg,png]);
  assert.throws(() => selectLocalOcrPages(Array(7).fill(png)), /6 belge/);
  assert.throws(() => selectLocalOcrPages(Array(4).fill({size:8 * 1024 * 1024,type:"image/jpeg"})), /24 MB/);
  assert.throws(() => selectLocalOcrPages([{ size: 60, type: "image/svg+xml" }]), /PNG veya JPEG/);
});
