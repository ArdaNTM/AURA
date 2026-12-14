import test from "node:test";
import assert from "node:assert/strict";
import { prepareOcrDocument, reviewOcrSection } from "../src/vision/localOcrDocument.ts";

const section = (id, page, text) => ({ id, page, text, file: "sakli.png", image_base64: "secret" });

test("document exports edited text in selected order, without source data", () => {
  const output = prepareOcrDocument([section(2, 4, "İkinci bölüm\r\nDüzeltilmiş."), section(1, 1, " Birinci bölüm. ")]);
  assert.equal(output, "İkinci bölüm\nDüzeltilmiş.\n\nBirinci bölüm.\n");
});

test("blocks blank, excessive, and bidirectional-control text without silent truncation", () => {
  for (const text of ["", "  ", "x".repeat(8001), "x\u202ey", "x\x00y", "x\u2067y"]) {
    assert.throws(() => reviewOcrSection(text));
  }
  assert.equal(reviewOcrSection("<script>bu yalnızca düz metin</script>"), "<script>bu yalnızca düz metin</script>");
  assert.throws(() => prepareOcrDocument([]));
  assert.throws(() => prepareOcrDocument([section(1, 25, "sayfa")]));
  assert.throws(() => prepareOcrDocument([section(1, 1, "a"), section(1, 2, "b")]));
  assert.throws(() => prepareOcrDocument(Array.from({ length: 24 }, (_, i) => section(i + 1, i + 1, "ş".repeat(8000)))));
});
