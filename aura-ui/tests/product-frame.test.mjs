import assert from "node:assert/strict";
import test from "node:test";
import { allowProductFrame, parseProductFrameObservation } from "../src/spatial/productFrame.ts";

const loopback = { protocol: "http:", hostname: "127.0.0.1" };

test("product snapshot requires a secure top-level loopback UI without a custom API origin", () => {
  assert.equal(allowProductFrame(loopback, true, true, ""), true);
  assert.equal(allowProductFrame(loopback, false, true, ""), false);
  assert.equal(allowProductFrame(loopback, true, false, ""), false);
  assert.equal(allowProductFrame(loopback, true, true, "https://example.test"), false);
  assert.equal(allowProductFrame({ ...loopback, hostname: "localhost" }, true, true, ""), false);
  assert.equal(allowProductFrame({ protocol: "https:", hostname: "aura.example.test" }, true, true, ""), false);
});

test("product observations distinguish model uncertainty, no result and legacy Core output", () => {
  const parse = parseProductFrameObservation;
  assert.deepEqual(parse('{"status":"observed","description":"  Yeşil bir kutu.  "}'), { kind: "observed", description: "Yeşil bir kutu." });
  assert.deepEqual(parse('{"status":"uncertain","description":"Etiket okunmuyor."}'), { kind: "uncertain", description: "Etiket okunmuyor." });
  assert.deepEqual(parse('{"status":"no_product"}'), { kind: "no_product" });
  assert.deepEqual(parse('{"description":" Bir kutu.\\nRengi yeşil. "}'), { kind: "legacy", description: "Bir kutu. Rengi yeşil." });
  assert.deepEqual(parse('{"description":"Tanımlanabilir ürün yok."}'), { kind: "no_product" });
});

test("only bounded, recognized outcome shapes can display product observations", () => {
  for (const invalid of [null, "hello", '{"description":"yes","action":"call"}', '{"description":9}',
    '{"description":" "}', JSON.stringify({ description: "x".repeat(421) }),
    '{"status":"verified","description":"Başka bir şema."}', '{"status":"uncertain"}',
    '{"status":"no_product","description":"Tanımlanmamalı."}',
    '{"status":"observed","description":"Bir kutu.","confidence":1}',
  ]) {
    assert.throws(() => parseProductFrameObservation(invalid));
  }
});
