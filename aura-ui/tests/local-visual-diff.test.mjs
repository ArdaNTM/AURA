import test from "node:test";
import assert from "node:assert/strict";
import { compareAlignedPixels, validateDiffRegion } from "../src/vision/localVisualDiff.ts";

const frame = () => ({width: 4, height: 3, data: Uint8ClampedArray.from({length: 48}, (_, i) => i % 4 === 3 ? 255 : 50)});
const rect = {x: 1, y: 1, width: 3, height: 2};
const pixel = (x,y) => (y * 4 + x) * 4;

test("compares cropped native pixels only, with inclusive per-channel threshold and absolute location", () => {
  const before = frame(), after = frame();
  after.data[pixel(0,0)] = 255; // excluded
  after.data[pixel(1,1) + 2] += 12;
  after.data[pixel(2,1) + 1] += 11; // below threshold
  after.data[pixel(3,2)] -= 30;
  const output = compareAlignedPixels(before, after, rect, 12);
  assert.equal(output.total, 6);
  assert.equal(output.count, 2);
  assert.equal(output.peak, 30);
  assert.equal(output.mean, 53 / 6);
  assert.deepEqual(output.bounds, {x: 1, y: 1, width: 3, height: 2});
  assert.deepEqual([...output.heat.slice(0, 4)], [255, 6, 0, 255]);
  assert.deepEqual([...output.beforeCrop.slice(0, 4)], [50, 50, 50, 255]);
  assert.deepEqual([...output.afterCrop.slice(0, 4)], [50, 50, 62, 255]);
  assert.equal(after.data[pixel(0,0)], 255);
});

test("rejects fractional, outside, oversized, mismatched data and missing thresholds", () => {
  for (const spec of [{...rect,x:0.5},{...rect,y:-1},{...rect,width:4},{...rect,height:3},{...rect,width:0}])
    assert.equal(validateDiffRegion(4,3,spec),false);
  assert.equal(validateDiffRegion(3000,3000,{x:200,y:300,width:1281,height:1}),false);
  for (const threshold of [0, 256, 1.5, Number.NaN]) assert.throws(() => compareAlignedPixels(frame(), frame(), rect, threshold));
  assert.throws(() => compareAlignedPixels(frame(), {...frame(),width:8}, rect, 12));
  assert.throws(() => compareAlignedPixels(frame(), {...frame(),data:new Uint8ClampedArray(0)}, rect, 12));
  const result = compareAlignedPixels(frame(), frame(), rect, 1);
  assert.deepEqual([result.count, result.peak, result.mean, result.bounds], [0, 0, 0, null]);
});

test("isolates changed pixels into an exact, transparent overlay without changing input pixels", async () => {
  const { compareAlignedPixels, makeChangedPixelLayer } = await import("../src/vision/localVisualDiff.ts");
  const rgba = (...pixels) => ({ width: 3, height: 1, data: Uint8ClampedArray.from(pixels.flat()) });
  const a = rgba([250, 10, 0, 255], [42, 42, 42, 255], [1, 2, 3, 255]);
  const b = rgba([255, 10, 0, 255], [42, 180, 42, 255], [1, 2, 3, 255]);
  const diff = compareAlignedPixels(a, b, { x: 0, y: 0, width: 3, height: 1 }, 10);
  assert.deepEqual([...makeChangedPixelLayer(diff)], [0, 0, 0, 0, 42, 180, 42, 255, 0, 0, 0, 0]);
  assert.deepEqual([...b.data], [255, 10, 0, 255, 42, 180, 42, 255, 1, 2, 3, 255]);
});

test("exports an inert review report with ranked and clipped hotspots in source coordinates", async () => {
  const { makeVisualReviewReport } = await import("../src/vision/localVisualDiff.ts");
  const width = 70, height = 68;
  const image = () => ({width, height, data: new Uint8ClampedArray(width * height * 4)});
  const before = image(), after = image();
  const region = { x: 2, y: 1, width: 66, height: 66 };
  for (const [x, y, d] of [[2, 1, 200], [66, 65, 50], [67, 66, 50], [65, 66, 3], [0, 0, 255]])
    after.data[(y * width + x) * 4] = d;
  const report = makeVisualReviewReport(compareAlignedPixels(before, after, region, 10), region, 10);
  assert.deepEqual(JSON.parse(JSON.stringify(report)), {
    format: "aura.visual-review.v1", region, threshold: 10, changedPixels: 3, totalPixels: 4356,
    peakRgbDelta: 200, meanMaxRgbDelta: 303 / 4356, changeBounds: region, hotspotTileSize: 64,
    hotspots: [
      { x: 66, y: 65, width: 2, height: 2, changedPixels: 2 },
      { x: 2, y: 1, width: 64, height: 64, changedPixels: 1 },
    ],
  });
});

test("focusing the changed bounds uses absolute source coordinates and excludes unchanged margins", async () => {
  const { compareAlignedPixels } = await import("../src/vision/localVisualDiff.ts");
  const width = 8, height = 6;
  const before = { width, height, data: new Uint8ClampedArray(width * height * 4) };
  const after = { ...before, data: before.data.slice() };
  after.data[(3 * width + 4) * 4] = 50;
  after.data[(4 * width + 5) * 4 + 1] = 45;
  const wide = compareAlignedPixels(before, after, { x: 2, y: 1, width: 6, height: 5 }, 12);
  assert.deepEqual(wide.bounds, { x: 4, y: 3, width: 2, height: 2 });
  const focused = compareAlignedPixels(before, after, wide.bounds, 12);
  assert.deepEqual(focused.bounds, wide.bounds);
  assert.equal(focused.count, wide.count);
  assert.equal(focused.total, 4);
  assert.equal(focused.heat.length, 16);
});
