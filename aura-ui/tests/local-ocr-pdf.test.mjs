import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { pdfOcrPageCount, pdfOcrRasterSize, pdfOcrScale } from "../src/vision/localOcrPdfLimits.ts";

test("local scan OCR allows a bounded total and one chosen page in a bounded raster", () => {
  assert.equal(pdfOcrPageCount(24), 24);
  for (const bad of [0, 25, Infinity, 4.2, "2"]) assert.throws(() => pdfOcrPageCount(bad));
  assert.equal(pdfOcrScale(612, 792), 2);
  assert.throws(() => pdfOcrScale(50, Infinity));
  assert.throws(() => pdfOcrScale(14401, 50));
  assert.throws(() => pdfOcrRasterSize(4096, 4096));
  for (const [w,h] of [[612,792],[2000,9800],[14400,14400],[500,14400]]) {
    const scale=pdfOcrScale(w,h);
    const size=pdfOcrRasterSize(w*scale,h*scale);
    assert.ok(size.width*size.height <= 3840*2160);
    assert.ok(Math.max(size.width,size.height)<=4096);
  }
});

test("scanned PDF uses only selected local bytes and raster, with no links, attachment or viewer sink", () => {
  const renderer = readFileSync(new URL("../src/vision/readLocalOcrPdf.ts",import.meta.url), "utf8");
  const owner = readFileSync(new URL("../src/components/LocalWindowPreview.tsx",import.meta.url), "utf8");
  assert.match(renderer, /getDocument\(\{\s*data: new Uint8Array\(buffer\), worker, \.\.\.localPdfOptions/);
  assert.match(renderer, /AnnotationMode\.DISABLE/);
  assert.match(renderer, /nativeWorker\.terminate\(\)/);
  assert.doesNotMatch(renderer, /getAttachments\(|getAnnotations\(|getJSActions\(|fetch\(|createObjectURL\(|localStorage|<iframe/);
  assert.match(owner, /onClick=\{\(\) => void pickDocumentPage\(index, async signal =>/);
  assert.match(owner, /image_base64: selection\.png/);
  assert.match(owner, /onClick=\{\(\) => void readPreview\(\)\}/);
});
