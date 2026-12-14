import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { prepareOcrEvidenceNote, verifyLocalOcrCrop } from "../src/vision/localOcrEvidence.ts";

const bytes = Buffer.from([8, 41, 12, 0, 144, 255]);
const sha256 = createHash("sha256").update(bytes).digest("hex");
const crop = { language: "tur", sha256, width: 80, height: 40 };
const lines = [
  { text: "Bu satır dışarıda", x: 2, y: 1, width: 40, height: 9 },
  { text: "Türkçe satır", x: 2, y: 11, width: 34, height: 9 },
  { text: "<metin-only>", x: 2, y: 21, width: 41, height: 9 },
];

test("note exports only explicitly picked lines in source order", () => {
  const blob = prepareOcrEvidenceNote({ ...crop, raw: "SHOULD NOT EXPORT" }, lines, [2, 1]);
  assert.ok(!blob.includes(lines[0].text));
  assert.ok(!blob.includes("SHOULD NOT EXPORT"));
  assert.deepEqual(JSON.parse(blob), {
    schema: "aura.local_ocr_note.v1",
    source: {
      language: "tur", preview_png_sha256: sha256, preview_width_px: 80, preview_height_px: 40,
      coordinate_system: "preview-relative-pixels",
    },
    trust: "UNTRUSTED_OCR_TEXT",
    lines: [
      { ordinal: 2, text: "Türkçe satır", box: { x: 2, y: 11, width: 34, height: 9 } },
      { ordinal: 3, text: "<metin-only>", box: { x: 2, y: 21, width: 41, height: 9 } },
    ],
  });
});
test("rejects invalid selection, provenance and out-of-crop geometry", () => {
  for (const selection of [[], [1, 1], [1, -1], [1, 3], [1.5], Array.from({ length: 33 }, (_, i) => i)]) {
    assert.throws(() => prepareOcrEvidenceNote(crop, lines, selection));
  }
  assert.throws(() => prepareOcrEvidenceNote({ ...crop, sha256: "wrong" }, lines, [1]));
  assert.throws(() => prepareOcrEvidenceNote({ ...crop, width: 32 }, lines, [1]));
  assert.throws(() => prepareOcrEvidenceNote(crop, [{ ...lines[0], text: "X\u202eY" }], [0]));
});
test("re-hashes exact bytes before treating OCR output as crop evidence", async () => {
  assert.equal(await verifyLocalOcrCrop(bytes.toString("base64"), sha256), sha256);
  await assert.rejects(verifyLocalOcrCrop(Buffer.from([0]).toString("base64"), sha256));
  await assert.rejects(verifyLocalOcrCrop(bytes.toString("base64"), sha256 + "x"));
  await assert.rejects(verifyLocalOcrCrop(bytes.toString("base64"), undefined));
});
