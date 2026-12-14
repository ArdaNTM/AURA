import assert from "node:assert/strict";
import test from "node:test";
import { rehearsalSelection, MAX_REHEARSAL_CHARS } from "../src/voice/rehearsalSelection.ts";

test("rehearsal selects only the requested contiguous text from the explicit review version", () => {
  const review = { text: "Başlangıç. Çarşamba günü. Son.", originalText: "Başlangıç. Salı günü. Son.", source: "microphone" };
  assert.equal(rehearsalSelection(review, "current", 11, 25), "Çarşamba günü.");
  assert.equal(rehearsalSelection(review, "original", 11, 21), "Salı günü.");
  assert.equal(rehearsalSelection({ ...review, originalText: undefined }, "original", 0, 4), null);
  assert.equal(rehearsalSelection(review, "unknown", 0, 4), null);
});

test("rehearsal rejects empty, out-of-bounds, control and partial UTF-16 selections", () => {
  const review = { text: " x\u202e🐱 ", source: "microphone" };
  for (const [start, end] of [[0, 0], [0, 1], [-1, 2], [1, 100], [3, 4], [4, 5], [2, 5], [1.5, 3]]) {
    assert.equal(rehearsalSelection(review, "current", start, end), null, `${start}:${end}`);
  }
  assert.equal(rehearsalSelection(review, "current", 3, 5), "🐱");
  const long = { text: "x".repeat(MAX_REHEARSAL_CHARS + 1), source: "microphone" };
  assert.equal(rehearsalSelection(long, "current", 0, MAX_REHEARSAL_CHARS)?.length, MAX_REHEARSAL_CHARS);
  assert.equal(rehearsalSelection(long, "current", 0, MAX_REHEARSAL_CHARS + 1), null);
});
