import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { appendReviewedTranscript, stageVoiceReview, voiceHudShortcut } from "../src/voice/reviewTranscript.ts";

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

test("each capture source stages a review and shortcuts stay on the HUD", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  for (const source of ["microphone", "continuous", "full-duplex"]) {
    assert.match(app, new RegExp(`stageTranscript\\(directive, "${source}"\\)`));
  }
  const callback = app.slice(app.indexOf("function applyVoiceHudShortcut"), app.indexOf("  const quick"));
  assert.match(callback, /setMainView\("capabilities"\)/);
  assert.doesNotMatch(callback, /executeDirective|fetch\(|runGovernedGoal|setCommand\(/);
});

test("only explicit edited transcription is added; the typed draft survives", () => {
  const original = "Notlar:\n";
  assert.equal(appendReviewedTranscript(original, "  Yanlış değil, düzeltilen Türkçe.  "), original + "Yanlış değil, düzeltilen Türkçe.");
  assert.equal(appendReviewedTranscript("İlk cümle.", "İkinci cümle."), "İlk cümle. İkinci cümle.");
  assert.equal(appendReviewedTranscript(original, " "), null);
  assert.equal(appendReviewedTranscript("ş".repeat(3999), "29"), null);
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const insert = app.slice(app.indexOf("function insertVoiceReview"), app.indexOf("function applyVoiceHudShortcut"));
  assert.match(insert, /appendReviewedTranscript\(command, voiceReview.text\)/);
  assert.doesNotMatch(insert, /executeDirective|handleSubmit|fetch\(/);
});
