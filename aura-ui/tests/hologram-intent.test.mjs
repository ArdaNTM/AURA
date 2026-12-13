import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { hologramIntentStatus, parseHologramIntent } from "../src/components/hologramIntent.ts";

test("natural Turkish expressions resolve to explicit scene actions", () => {
  assert.deepEqual(parseHologramIntent("Hey AURA, lütfen motoru parçalarına ayır!"), { action: "split", subject: "motor" });
  assert.deepEqual(parseHologramIntent("Odayı parçalarına ayırır mısın?"), { action: "split", subject: "room" });
  assert.deepEqual(parseHologramIntent("Modeli eski haline getir."), { action: "assemble", subject: null });
  assert.deepEqual(parseHologramIntent("Enerji akışını göster"), { action: "show-flow", subject: null });
  assert.deepEqual(parseHologramIntent("Motor animasyonunu duraklat"), { action: "pause-animation", subject: null });
});

test("questions about other features, quoted or compound demands never become scene controls", () => {
  for (const input of ["Bugün ne yapacağım?", "Sistemi tara", "Motoru çalıştır", "motoru parçalarına ayırma",
    '"motoru parçalarına ayır"', "motoru parçalarına ayır ve uygulamayı kapat",
    "motoru parçalarına ayır\nve sonra devam et", "bana motoru nasıl parçalara ayıracağımı anlat"]) {
    assert.equal(parseHologramIntent(input), null, input);
  }
});

test("model and renderer scope resist stale or mismatched intent", () => {
  const split = parseHologramIntent("Motoru parçalarına ayır");
  assert.equal(hologramIntentStatus(split, null), "no-scene");
  assert.equal(hologramIntentStatus(split, "room-v1"), "wrong-scene");
  assert.equal(hologramIntentStatus(split, "motor-v1"), "ready");
  assert.equal(hologramIntentStatus(parseHologramIntent("Akışı göster"), "house-v1"), "requires-engine");
});

test("scene intent enters only the explicit submit route and the 3D component", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const submit = app.slice(app.indexOf("  function handleSubmit("), app.indexOf("  const coreStatus"));
  assert.match(submit, /parseHologramIntent\(text\)/);
  assert.match(submit, /hologramControls\.current\?\.perform/);
  assert.match(submit, /\} else \{\s+void executeDirective\(text, explicitlySentAt\)/);
});

test("Turkish zoom and rotation commands are exact, scoped scene shortcuts", () => {
  for (const [phrase, action, subject] of [
    ["Modeli biraz yakınlaştır", "zoom-in", null],
    ["Evi uzaklaştırır mısın?", "zoom-out", "house"],
    ["Motoru sola çevir", "rotate-left", "motor"],
    ["Hey AURA, karakteri sağa döndürür müsün?", "rotate-right", "character"],
  ]) assert.deepEqual(parseHologramIntent(phrase), {action,subject});
  for (const phrase of ["Kamerayı yakınlaştır", "Sağa döndürme", "Modeli sağa döndür ve notu kaydet", "Modeli nasıl yakınlaştırırım?"]) {
    assert.equal(parseHologramIntent(phrase),null);
  }
  assert.equal(hologramIntentStatus(parseHologramIntent("Evi biraz yakınlaştır"),"motor-v1"),"wrong-scene");
});
