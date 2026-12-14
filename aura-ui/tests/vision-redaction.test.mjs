import assert from "node:assert/strict";
import test from "node:test";
import { cropMasks, intersectPixels, MAX_VISION_REDACTIONS } from "../src/vision/visionRedaction.ts";

const source = { x: 0, y: 0, width: 1400, height: 900 };
const crop = { x: 100, y: 60, width: 1100, height: 500 };

test("redaction stays in source pixel coordinates and clips to the outgoing crop", () => {
  const edge = { x: 95, y: 55, width: 12, height: 12 };
  const outside = { x: 80, y: 40, width: 20, height: 20 };
  const inside = { x: 400, y: 200, width: 15, height: 20 };
  assert.deepEqual(cropMasks(source, crop, [edge, outside, inside]), [
    { x: 0, y: 0, width: 7, height: 7 },
    { x: 300, y: 140, width: 15, height: 20 },
  ]);
  assert.equal(intersectPixels(outside, crop), null);
});

test("rejects fractional, outside, negative or excessive masks", () => {
  for (const mask of [{ x: 0.1, y: 0, width: 20, height: 20 },
    { x: -1, y: 0, width: 20, height: 20 }, { x: 0, y: 0, width: -2, height: 20 },
    { x: 1200, y: 0, width: 201, height: 20 }]) {
    assert.throws(() => cropMasks(source, crop, [mask]));
  }
  assert.throws(() => cropMasks(source, crop, Array(MAX_VISION_REDACTIONS + 1).fill(
    { x: 0, y: 0, width: 1, height: 1 })));
});
