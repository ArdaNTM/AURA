import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { allowLocalSceneCamera, cameraIssueMessage, createSceneCameraSession } from "../src/spatial/sceneCameraSession.ts";
class Track extends EventTarget {
  constructor(kind = "video", readyState = "live") { super(); this.kind = kind; this.readyState = readyState; this.stops = 0; }
  stop() { this.stops++; this.readyState = "ended"; }
}
const stream = (...tracks) => ({ getTracks: () => tracks });
const tick = () => Promise.resolve();
test("only top-level secure loopback sessions may show camera controls", () => {
  for (const origin of ["http://localhost:5173", "http://127.0.0.1:8002", "https://[::1]:5173"]) {
    assert.equal(allowLocalSceneCamera(origin, true, true), true);
    assert.equal(allowLocalSceneCamera(origin, false, true), false);
    assert.equal(allowLocalSceneCamera(origin, true, false), false);
  }
  for (const origin of ["https://example.test", "file:///test", "null", "https://localhost.example.test"]) {
    assert.equal(allowLocalSceneCamera(origin, true, true), false);
  }
});
test("no auto-start or duplicate request; native ending releases the stream", async () => {
  const track = new Track(), events = [];
  let asks = 0;
  const controller = createSceneCameraSession({
    allowed: () => true,
    request: async constraints => { asks++; assert.equal(constraints.audio, false); return stream(track); },
    publish: (state, media) => events.push([state, !!media]),
  });
  assert.equal(asks, 0);
  await Promise.all([controller.start(), controller.start()]);
  assert.equal(asks, 1);
  assert.deepEqual(events, [["requesting", false], ["live", true]]);
  track.dispatchEvent(new Event("ended"));
  assert.equal(track.stops, 1);
  assert.deepEqual(events.at(-1), ["off", false]);
});
test("disposes late results without overwriting a newer session and refuses invisible starts", async () => {
  let allowed = true, fulfill;
  const results = [];
  const ctrl = createSceneCameraSession({
    allowed: () => allowed,
    request: () => new Promise(resolve => { fulfill = resolve; }),
    publish: state => results.push(state),
  });
  const a = ctrl.start();
  await tick();
  const old = fulfill;
  ctrl.stop();
  allowed = false;
  await ctrl.start();
  assert.equal(fulfill, old);
  allowed = true;
  const b = ctrl.start();
  const fresh = new Track();
  fulfill(stream(fresh));
  await b;
  const stale = new Track();
  old(stream(stale));
  await a;
  assert.equal(stale.stops, 1);
  assert.equal(fresh.stops, 0);
  assert.deepEqual(results, ["requesting", "off", "requesting", "live"]);
  ctrl.stop();
  assert.equal(fresh.stops, 1);
});
test("denied requests and unexpected audio tracks do not preview anything", async () => {
  const video = new Track(), audio = new Track("audio");
  for (const request of [async () => { throw new Error("denied"); }, async () => stream(video, audio)]) {
    const states = [];
    await createSceneCameraSession({
      allowed: () => true, request, publish: (value, received) => { states.push(value); assert.equal(received, null); },
    }).start();
    assert.deepEqual(states, ["requesting", "unavailable"]);
  }
  assert.equal(video.stops, 1);
  assert.equal(audio.stops, 1);
});
test("only the mounted scene has the preview; hide and unmount stop it without data sinks", () => {
  const ui = readFileSync(new URL("../src/components/SceneCameraPreview.tsx", import.meta.url), "utf8");
  const scene = readFileSync(new URL("../src/components/DynamicHologram3D.tsx", import.meta.url), "utf8");
  assert.match(scene, /active && !unavailable && <SceneCameraPreview key=\{sceneKey\}/);
  assert.match(ui, /else void lifecycle.current\?\.start\(\)/);
  assert.match(ui, /visibilitychange/);
  assert.match(ui, /pagehide/);
  assert.doesNotMatch(ui, /fetch\(|localStorage|MediaRecorder|captureStream|ipcRenderer/);
});

test("camera facing preference is ideal only and requires a fresh explicit start", async () => {
  const constraints = [];
  const ctrl = createSceneCameraSession({
    allowed: () => true,
    request: async value => { constraints.push(value); return stream(new Track()); },
    publish: () => {},
  });
  assert.equal(constraints.length, 0);
  await ctrl.start("environment");
  await ctrl.start("user"); // No second request or automatic hardware switch while live.
  assert.equal(constraints.length, 1);
  assert.deepEqual(constraints[0].video.facingMode, { ideal: "environment" });
  ctrl.stop();
  await ctrl.start("user");
  assert.deepEqual(constraints[1].video.facingMode, { ideal: "user" });
  ctrl.stop();
  await ctrl.start();
  assert.equal(constraints[2].video.facingMode, undefined);
  assert.ok(constraints.every(value => value.audio === false));
  ctrl.stop();
});

test("camera failure reasons stay local, actionable, and never echo browser error text", async () => {
  for (const [name, issue, hint] of [
    ["NotAllowedError", "denied", /site ayarlarından/],
    ["NotFoundError", "missing", /Kamera bulunamadı/],
    ["NotReadableError", "busy", /diğer uygulamaları/],
    ["OverconstrainedError", "settings", /Otomatik/],
    ["UnknownError", "unknown", /İzni ve cihazı/],
  ]) {
    const reports = [];
    await createSceneCameraSession({
      allowed: () => true,
      request: async () => { throw new DOMException("PRIVATE-CAMERA-ID", name); },
      publish: (state, media, reason) => reports.push([state, media, reason]),
    }).start();
    assert.deepEqual(reports.at(-1), ["unavailable", null, issue]);
    assert.match(cameraIssueMessage(issue), hint);
    assert.doesNotMatch(cameraIssueMessage(issue), /PRIVATE-CAMERA-ID/);
  }
});
