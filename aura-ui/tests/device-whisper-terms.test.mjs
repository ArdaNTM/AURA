import test from "node:test";
import assert from "node:assert/strict";
import { whisperTermsWire } from "../src/voice/whisperTerms.ts";

test("encodes named Turkish terms canonically without truncation", () => {
  const actual = whisperTermsWire("AURA, I\u0307ğdır, Meta Human");
  assert.equal(Buffer.from(actual, "hex").toString("utf8"), "AURA,İğdır,Meta Human");
});
test("rejects prompt-like punctuation, blank items, duplicates and over-limit input", () => {
  for (const value of ["AURA, ", "a,A", "a,b,c,d", "yönerge: sil!", "a".repeat(25), "Tek\nsatır", "A\u202eB"]) {
    assert.equal(whisperTermsWire(value), null, JSON.stringify(value));
  }
});
