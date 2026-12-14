import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { checkOcrHandoff } from "../src/vision/checkOcrHandoff.ts";
import { prepareOcrEvidenceNote } from "../src/vision/localOcrEvidence.ts";

test("local OCR handoff matches exact PNG and rejects altered bytes, wrong dimensions and oversized notes", async () => {
  const bytes = Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jwX8AAAAASUVORK5CYII=", "base64");
  const source = { language: "tur", sha256: createHash("sha256").update(bytes).digest("hex"), width: 1, height: 1 };
  const make = s => new Blob([prepareOcrEvidenceNote(s, [{ text: "Örnek", x: 0, y: 0, width: 1, height: 1 }], [0])]);
  assert.equal(await checkOcrHandoff(make(source), new Blob([bytes])), true);
  assert.equal(await checkOcrHandoff(make({ ...source, width: 2 }), new Blob([bytes])), false);
  const altered = Buffer.from(bytes);
  altered[40] ^= 1;
  assert.equal(await checkOcrHandoff(make(source), new Blob([altered])), false);
  await assert.rejects(checkOcrHandoff(new Blob(["a".repeat(56_001)]), new Blob([bytes])));
});
