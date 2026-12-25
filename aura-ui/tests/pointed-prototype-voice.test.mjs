import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { createPointedVoiceBinding, normalizePointedVoiceText } from "../src/spatial/pointedVoiceBinding.ts";
import { hitsLocalMesh } from "../src/spatial/localGlbPreview.ts";

test("voice ticket binds one live scene revision and cannot survive loss followed by reacquisition", () => {
  let now = 100;
  const use = createPointedVoiceBinding(() => now);
  const a = {}, b = {};
  assert.equal(use.ticket(a), null);
  use.observe(a, true);
  const original = use.ticket(a);
  now += 100;
  assert.equal(use.canUse(original, a), true);
  assert.equal(use.canUse(original, b), false);
  use.observe(a, false);
  use.observe(a, true);
  assert.equal(use.canUse(original, a), false);
  const newTicket = use.ticket(a);
  now += 401;
  assert.equal(use.canUse(newTicket, a), false);
  use.observe(a, true);
  const timed = use.ticket(a);
  for (let i = 0; i < 100; i++) { now += 220; use.observe(a, true); }
  assert.equal(use.canUse(timed, a), false);
});

test("point intersects actual projected geometry rather than the whole scene", () => {
  const triangle = [[105, 50], [215, 50], [160, 156]];
  assert.equal(hitsLocalMesh([...triangle, ...triangle.slice().reverse()], 0.5, 0.5), true);
  assert.equal(hitsLocalMesh(triangle, 0.95, 0.95), false);
  assert.equal(hitsLocalMesh(triangle, NaN, 0.5), false);
  assert.equal(hitsLocalMesh([[1, 1], [2, 2], [3, 3]], 0.01, 0.01), false);
});

test("local microphone draft cannot invoke tools, save files, or change the model before review", () => {
  const get = path => readFileSync(new URL(path, import.meta.url), "utf8");
  const hook = get("../src/voice/usePointedPrototypeVoice.ts");
  const capture = get("../src/voice/recordPointedVoice.ts");
  const view = get("../src/components/ParametricObjectPreview.tsx");
  assert.doesNotMatch(hook + capture, /SpeechRecognition|localStorage|executeTool|\.download/);
  assert.match(hook, /if \(!matching\(\)\) return/);
  assert.match(capture, /const MAX_TIME = 4000/);
  assert.match(capture, /finally \{ stream\.getTracks\(\)\.forEach/);
  assert.match(view, /value = voice\.takeReviewedDraft\(\);\s+if \(value\) void revise\(value\)/);
});

test("speech unit normalization stays confined to the reviewed text", () => {
  assert.equal(normalizePointedVoiceText("AURA, bu modelin yüksekliğini beş milimetre artır."),
    "yüksekliğini 5 mm artır.");
  assert.equal(normalizePointedVoiceText("Genişliğini 10 santimetre yap"), "genişliğini 10 cm yap");
});
