import test from "node:test";
import assert from "node:assert/strict";
import { selectedVoiceTaskPlan, selectedVoiceTaskTitle, validVoiceTaskTitle, voicePlanTitles } from "../src/voice/voiceTaskTitle.ts";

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

test("only explicit selection enters the voice plan, preserving Turkish and literal punctuation", () => {
  const part = "İzmir’i ara; Iğdır’ı not et.\r\nRaporu yaz.";
  const full = "Hariç: parola.\n" + part + "\nHariç: ekranı kapat.";
  const start = full.indexOf(part);
  const picked = selectedVoiceTaskPlan(full, start, start + part.length);
  assert.equal(picked, part.replace("\r\n", "\n"));
  assert.deepEqual(voicePlanTitles(picked), ["İzmir’i ara; Iğdır’ı not et.", "Raporu yaz."]);
  assert.equal(selectedVoiceTaskPlan(full, start, start), null);
  assert.equal(selectedVoiceTaskPlan(full, -1, 15), null);
  assert.equal(voicePlanTitles("A; B. Sonraki görev C"), null);
});

test("rejects ambiguous/unsafe and out-of-budget voice plans before confirmation", () => {
  for (const draft of ["A\nA", "A\nB\tC", "A\n" + "B".repeat(161), Array.from({length: 13}, (_, i) => String(i)).join("\n")]) {
    assert.equal(voicePlanTitles(draft), null);
  }
  for (const draft of ["A\u202EB\nC", "aura-chat-" + "x".repeat(32), "X".repeat(1941)]) {
    assert.equal(selectedVoiceTaskPlan(draft, 0, draft.length), null);
  }
  assert.equal(voicePlanTitles("A\nsecret-token", "secret-token"), null);
});
