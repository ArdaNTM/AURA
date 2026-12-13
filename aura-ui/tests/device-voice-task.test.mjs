import test from "node:test";
import assert from "node:assert/strict";
import { selectedVoiceTaskTitle, validVoiceTaskTitle } from "../src/voice/voiceTaskTitle.ts";

test("keeps literal Turkish text, selected passage or complete short transcript, never interprets actions", () => {
  const full = "Bugün Ece’yi ara.\nYarın İğdır biletlerine bak.";
  const title = "Yarın İğdır biletlerine bak.";
  assert.equal(selectedVoiceTaskTitle(full, full.indexOf(title), full.length), title);
  assert.equal(selectedVoiceTaskTitle(" Sözleşmeyi oku ", 4, 4), "Sözleşmeyi oku");
  assert.equal(selectedVoiceTaskTitle(full, 0, 0), null);
  assert.equal(selectedVoiceTaskTitle("2026/12/14'te komutu çalıştır", 0, 0), "2026/12/14'te komutu çalıştır");
});

test("rejects secrets, controls, invalid boundaries and overlong titles without truncation", () => {
  assert.equal(validVoiceTaskTitle("a".repeat(160)), true);
  assert.equal(validVoiceTaskTitle("a".repeat(161)), false);
  assert.equal(validVoiceTaskTitle("A\u202EB"), false);
  assert.equal(validVoiceTaskTitle("A\u00a0B"), false);
  assert.equal(validVoiceTaskTitle("aura-web-" + "x".repeat(43)), false);
  assert.equal(validVoiceTaskTitle("özel kelime", "özel"), false);
  assert.equal(selectedVoiceTaskTitle("Türkçe", 0, 10), null);
  assert.equal(selectedVoiceTaskTitle("A".repeat(4010), 30, 50), null);
});
