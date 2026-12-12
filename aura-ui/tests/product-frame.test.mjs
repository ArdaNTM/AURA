import assert from "node:assert/strict";
import test from "node:test";
import { allowProductFrame, parseProductFrameDescription } from "../src/spatial/productFrame.ts";

const loopback = { protocol: "http:", hostname: "127.0.0.1" };

test("product snapshot requires a secure top-level loopback UI without a custom API origin", () => {
  assert.equal(allowProductFrame(loopback, true, true, ""), true);
  assert.equal(allowProductFrame(loopback, false, true, ""), false);
  assert.equal(allowProductFrame(loopback, true, false, ""), false);
  assert.equal(allowProductFrame(loopback, true, true, "https://example.test"), false);
  assert.equal(allowProductFrame({ ...loopback, hostname: "localhost" }, true, true, ""), false);
  assert.equal(allowProductFrame({ protocol: "https:", hostname: "aura.example.test" }, true, true, ""), false);
});

test("the model can only supply a bounded text description, not actions or commands", () => {
  assert.equal(parseProductFrameDescription('{"description":" Bir kutu.\\nRengi yeşil. "}'), "Bir kutu. Rengi yeşil.");
  for (const invalid of [null, "hello", '{"description":"yes","action":"call"}', '{"description":9}', '{"description":" "}', JSON.stringify({ description: "x".repeat(421) })]) {
    assert.throws(() => parseProductFrameDescription(invalid));
  }
});
