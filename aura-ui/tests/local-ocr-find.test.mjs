import test from "node:test";
import assert from "node:assert/strict";
import { findLocalOcrText } from "../src/vision/localOcrFind.ts";

test("finds literal Turkish text and preserves page, line and exact excerpt", () => {
  const sections = [
    { id: 2, page: 5, text: "Adres\r\n📄 İSTANBUL Teslimat" },
    { id: 8, page: 8, text: "IŞIK + İstanbul + [a]" },
  ];
  assert.deepEqual(findLocalOcrText(sections, "istanbul"), { total: 2, hits: [
    { section: 1, page: 5, line: 2, before: "📄 ", match: "İSTANBUL", after: " Teslimat" },
    { section: 2, page: 8, line: 1, before: "IŞIK + ", match: "İstanbul", after: " + [a]" },
  ] });
  assert.equal(findLocalOcrText(sections, "[a]").total, 1);
  assert.equal(findLocalOcrText(sections, "ışık").total, 1);
  assert.equal(findLocalOcrText(sections, "ișik").total, 0);
});

test("bounds visible hits and context without altering counts or splitting Unicode", () => {
  const data = [{ id: 1, page: 2, text: "🟦".repeat(90) + "fatura ".repeat(100) }];
  const result = findLocalOcrText(data, "FATURA");
  assert.equal(result.total, 100);
  assert.equal(result.hits.length, 32);
  assert.equal(result.hits[0].before, "…" + "🟦".repeat(72));
  assert.equal(result.hits[0].match, "fatura");
  assert.ok(result.hits[0].after.endsWith("…"));
  for (const invalid of ["x", "a\nb", "\u202E fatura", "f".repeat(101)]) {
    assert.throws(() => findLocalOcrText(data, invalid));
  }
  assert.throws(() => findLocalOcrText([{ id: 0, page: 3, text: "fatura" }], "fatura"));
});
