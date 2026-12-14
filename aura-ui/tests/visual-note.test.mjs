import assert from "node:assert/strict";
import test from "node:test";
import { makeVisualNote } from "../src/vision/visualNote.ts";

const key = "aura-web-" + "x".repeat(43);

test("only explicit human title and edited description go into the existing text-only clip schema", () => {
  assert.deepEqual(makeVisualNote("  Mutfak  ", "  Şişe sağda.\nFincan solda.  ", key), {
    message: "Görsel notu: Mutfak", answer: "Şişe sağda.\nFincan solda.",
  });
});

test("rejects empty or oversized content, multiline titles, controls and accidental credentials", () => {
  for (const [title, body, session] of [
    [" ", "Fincan", key], ["Ürün", "", key], ["Başlık\nsatır", "Fincan", key], ["Ürün", "bardak\0", key],
    ["ş".repeat(141), "Fincan", key], ["Ürün", "ş".repeat(2001), key], ["Ürün", "Fincan", ""],
    [key, "Fincan", key], ["Ürün", "aura-chat-" + "y".repeat(43), key], ["Ürün", "aura-core-" + "z".repeat(43), key],
  ]) assert.equal(makeVisualNote(title, body, session), null);
});
