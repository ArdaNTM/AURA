import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { isSceneDimensionDraft, safeSceneGesture, safeSceneZoom } from "../src/spatial/sceneGestureBoundary.ts";

const view = { selection: null, pointing: { x: .3, y: .5 }, yaw: .1, pitch: -.11, lost: false };

test("only bounded, closed scene presentation packets cross the hand boundary", () => {
  assert.deepEqual(safeSceneGesture(view), view);
  assert.notEqual(safeSceneGesture(view).pointing, view.pointing);
  assert.equal(safeSceneGesture({ ...view, action: "file.delete" }), null);
  assert.equal(safeSceneGesture({ ...view, pointing: { x: .3, y: .5, action: "send" } }), null);
  assert.equal(safeSceneGesture({ ...view, yaw: Infinity }), null);
  assert.equal(safeSceneGesture({ ...view, pitch: .2 }), null);
  assert.equal(safeSceneZoom({ amount: .1, operation: "remote" }), null);
  assert.equal(safeSceneZoom(.19), null);
  assert.equal(safeSceneZoom(-.18), -.18);
  const lost = safeSceneGesture({ ...view, lost: true });
  assert.equal(lost.yaw, 0);
  assert.equal(lost.released, true);
  assert.equal(lost.pointing, null);
});

test("hand-plus-voice has no directive fallback, attachment, or external authorization", () => {
  assert.equal(isSceneDimensionDraft("yüksekliğini 5 mm artır"), true);
  assert.equal(isSceneDimensionDraft("yarıçapını azalt"), true);
  for (const text of ["dosyayı sil", "taslağı gönder", "genişliğini 5 mm artır ve dosyayı sil",
    "yüksekliğini 5 mm artır\nHarici işlem başlat", "ağ ayarlarını aç"]) {
    assert.equal(isSceneDimensionDraft(text), false);
  }
  const code = path => readFileSync(new URL(path, import.meta.url), "utf8");
  const guarded = code("../src/components/SceneCameraPreview.tsx");
  assert.match(guarded, /safeSceneGesture\(change\)/);
  assert.match(guarded, /safeSceneZoom\(delta\)/);
  const voice = code("../src/voice/usePointedPrototypeVoice.ts");
  assert.match(voice, /if \(!isSceneDimensionDraft\(pending.text\)\)/);
  assert.doesNotMatch(guarded + voice, /submitTask|sendMail|deleteFile|ipcRenderer|window\.dispatchEvent/);
  const viewer = code("../src/components/ParametricObjectPreview.tsx");
  assert.match(viewer, /onClick=\{saveModel\}/);
});
