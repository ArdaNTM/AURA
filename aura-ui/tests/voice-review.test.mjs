import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { correctedVoiceReview, MAX_VOICE_REVIEW_EDIT_LENGTH, originalVoiceReview, stageVoiceReview, voiceHudShortcut } from "../src/voice/reviewTranscript.ts";

test("local voice shortcuts match whole Turkish phrases only", () => {
  assert.equal(voiceHudShortcut(" AURA, SİSTEM DURUMUNU GÖSTER! "), "status");
  assert.equal(voiceHudShortcut("Yetenek merkezini ac\u0327."), "capabilities");
  assert.equal(voiceHudShortcut("Aura ana ekrana dön"), "hud");
  for (const candidate of ["Sistem durumunu gösterme", "AURA şunu yaz: sistem durumunu göster",
    "AURA sistem durumunu göster ve sonra dosyaları aç", "Ana ekrana dön. Başka iş yap.", "aurasistem durumunu göster"]) {
    assert.equal(voiceHudShortcut(candidate), null, candidate);
  }
});

test("capture cannot replace a transcript already shown for review", () => {
  assert.equal(stageVoiceReview(null, " \n  ", "microphone"), null);
  const first = stageVoiceReview(null, "  Bugün hava durumu nasıl? ", "continuous");
  assert.deepEqual(first, { text: "Bugün hava durumu nasıl?", source: "continuous" });
  assert.equal(stageVoiceReview(first, "Sonradan algılanan metin", "full-duplex"), first);
});

test("local correction validates text while preserving the original capture source and timing", () => {
  const timing = { lastVoiceAt: 6, vadAt: 12, finalAsrAt: 24 };
  const pending = { text: "Tane", source: "full-duplex", timing };
  assert.equal(correctedVoiceReview(pending, "  \n "), null);
  assert.equal(correctedVoiceReview(pending, "a".repeat(MAX_VOICE_REVIEW_EDIT_LENGTH + 1)), null);
  assert.equal(correctedVoiceReview(pending, " Tane "), pending);
  const updated = correctedVoiceReview(pending, "  Türkçe metin.\nİkinci satır. ");
  assert.equal(updated.text, "Türkçe metin.\nİkinci satır.");
  assert.equal(updated.source, pending.source);
  assert.equal(updated.timing, timing);
  assert.equal(pending.text, "Tane");
  assert.equal(stageVoiceReview(updated, "Geç gelen kayıt", "continuous"), updated);
});

test("restoring after multiple corrections keeps the initial capture and removes the edited marker", () => {
  const first = stageVoiceReview(null, "Özgün kayıt.", "microphone");
  assert.equal(originalVoiceReview(first), first);
  const once = correctedVoiceReview(first, "İlk düzeltme.");
  const twice = correctedVoiceReview(once, "İkinci düzeltme.");
  assert.equal(twice.originalText, first.text);
  assert.deepEqual(originalVoiceReview(twice), first);
  assert.deepEqual(correctedVoiceReview(twice, " Özgün kayıt. "), first);
  const fresh = stageVoiceReview(null, "Yeni kayıt.", "full-duplex");
  assert.equal(fresh.originalText, undefined);
});

test("each capture source stages a review and shortcuts stay on the HUD", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  for (const source of ["microphone", "continuous", "full-duplex"]) {
    assert.match(app, new RegExp(`stageTranscript\\(directive, "${source}"(?:, timing)?\\)`));
  }
  const callback = app.slice(app.indexOf("function applyVoiceHudShortcut"), app.indexOf("  function inspectPart"));
  assert.match(callback, /setMainView\("capabilities"\)/);
  assert.doesNotMatch(callback, /executeDirective|fetch\(|runGovernedGoal|setCommand\(/);
});

test("direct send is a separate explicit choice on the same review, with no draft overwrite", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const card = readFileSync(new URL("../src/components/VoiceTranscriptReview.tsx", import.meta.url), "utf8");
  const direct = app.slice(app.indexOf("function sendVoiceReview"), app.indexOf("function insertVoiceReview"));
  assert.match(direct, /voiceReview !== reviewed \|\| command.trim\(\) \|\| blocked/);
  assert.match(direct, /if \(!submitExplicitCommand\(reviewed.text, explicitlySentAt\)\) return;/);
  assert.match(direct, /finishReview\(reviewed.timing, explicitlySentAt\)/);
  assert.match(card, /!hasDraft && <button type="button"[^>]+disabled=\{blocked\}\s+onClick=\{\(\) => onSend\(pending\)\}>Bu metni gönder/);
});
