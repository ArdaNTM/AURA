import test from "node:test";
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { displaySourceText, inspectSourcePair } from "../src/developer/localSourcePair.ts";

const digest = value => createHash("sha256").update(value).digest("hex");
const snapshot = text => ({ text, sha256: digest(text), utf8_bytes: Buffer.byteLength(text) });
const data = { version: 1, status: "source_pair_review_only", target: "src/örnek.py",
  base_commit: "a".repeat(40), staged_tree: "b".repeat(40), draft_id: "c".repeat(64), patch_sha256: "d".repeat(64),
  before: snapshot("ortak\neski\nson\n"), after: snapshot("ortak\nyeni\nek\nson\n") };
const encode = value => new TextEncoder().encode(JSON.stringify(value) + "\n");

test("exact independent pin and both byte digests produce aligned change boundaries", async () => {
  const bytes = encode(data);
  const review = await inspectSourcePair(bytes, digest(bytes));
  assert.equal(review.prefix, 1);
  assert.equal(review.suffix, 2);
  assert.deepEqual(review.after.slice(review.prefix, -review.suffix), ["yeni", "ek"]);
  assert.equal(review.before.at(-1), "");
});

test("rejects altered UTF-8 bytes, inner digest, and unrelated wire schema", async () => {
  const bytes = encode(data);
  await assert.rejects(inspectSourcePair(bytes, "0".repeat(64)));
  for (const bad of [{ ...data, status: "inject" }, { ...data, before: { ...data.before, text: "değişmiş" } },
    { ...data, after: { ...data.after, utf8_bytes: 0 } }]) {
    const changed = encode(bad);
    await assert.rejects(inspectSourcePair(changed, digest(changed)));
  }
});

test("unsafe display controls are visible but original source is not modified", () => {
  const text = "a\u202eb\u200b\u0000\tc";
  assert.equal(displaySourceText(text), "a⟦U+202E⟧b⟦U+200B⟧⟦U+0000⟧\tc");
});
