import assert from "node:assert/strict";
import test from "node:test";
import { analyzeChatDocument } from "../src/documents/chatDocumentAnalysis.ts";

function file(name, contents) {
  const bytes = new TextEncoder().encode(contents);
  return { name, size: bytes.byteLength, arrayBuffer: async () => bytes.buffer };
}

test("chat document analysis preserves text line and CSV cell provenance without executing formulas", async () => {
  const signal = new AbortController().signal;
  const text = await analyzeChatDocument(file("not.md", "Başlangıç\nAranan Türkçe kayıt"), "türkçe", signal);
  assert.deepEqual(text.findings, [{ citation: "Satır 2", excerpt: "Aranan Türkçe kayıt" }]);
  const table = await analyzeChatDocument(file("not.csv", "ad,not\nAda,aranan satır\nDeniz,=aranan"), "aranan", signal);
  assert.deepEqual(table.findings.map(hit => hit.citation), ["Satır 2 · sütun 2", "Satır 3 · sütun 2"]);
  assert.equal(table.findings[1].excerpt, "=aranan");
});

test("cancelled document analysis reads no file", async () => {
  const controller = new AbortController();
  controller.abort();
  let called = false;
  await assert.rejects(() => analyzeChatDocument({
    name: "test.txt", size: 2, arrayBuffer: async () => { called = true; return new ArrayBuffer(2); },
  }, "test", controller.signal));
  assert.equal(called, false);
});
