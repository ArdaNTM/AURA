import test from "node:test";
import assert from "node:assert/strict";
import { projectOcrReview } from "../src/vision/projectOcrReview.ts";

const frame = { width: 940, height: 630 };
const crop = { x: 140, y: 80, width: 300, height: 320 };

test("adds nonzero crop offset while preserving line geometry", () => {
  assert.deepEqual(projectOcrReview(frame, crop, { x: 21, y: 43, width: 101, height: 14 }),
    { x: 161, y: 123, width: 101, height: 14 });
});

test("rejects fractional, outside, and zero geometry rather than clipping", () => {
  for (const line of [
    { x: 1.5, y: 0, width: 5, height: 1 },
    { x: 296, y: 0, width: 5, height: 1 },
    { x: 10, y: 1, width: 0, height: 1 },
  ]) assert.equal(projectOcrReview(frame, crop, line), null);
  assert.equal(projectOcrReview(frame, { ...crop, x: 700 }, { x: 1, y: 1, width: 5, height: 1 }), null);
});
