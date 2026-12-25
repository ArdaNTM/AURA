import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { allowLocalSceneCamera, createSceneCameraSession } from "../src/spatial/sceneCameraSession.ts";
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

test("the image tools preview has its own control, not dependent on a 3D scene", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const camera = readFileSync(new URL("../src/components/SceneCameraPreview.tsx", import.meta.url), "utf8");
  assert.match(app, /image:.*<SceneCameraPreview \/>/);
  assert.match(camera, /Kayıt kapalı/);
  assert.match(camera, /localOcr && state === "live" && ready/);
  assert.match(camera, /attributeFilter: \["hidden", "inert"\]/);
});

test("hidden panels refuse new starts and do not leave a second camera live", async () => {
  const { claimLocalCameraPreview, sceneCameraVisible } = await import("../src/spatial/sceneCameraSession.ts");
  let hidden = false;
  const panel = { closest: () => hidden ? {} : null };
  assert.equal(sceneCameraVisible(panel, "hidden"), false);
  assert.equal(sceneCameraVisible(panel, "visible"), true);
  const a = new Track(), b = new Track(), states = [];
  let secondRequests = 0;
  const first = createSceneCameraSession({ allowed: () => sceneCameraVisible(panel, "visible"),
    claim: claimLocalCameraPreview, request: async () => stream(a), publish: value => states.push(value) });
  const second = createSceneCameraSession({ allowed: () => true, claim: claimLocalCameraPreview,
    request: async () => { secondRequests++; return stream(b); }, publish: value => states.push(value) });
  await first.start();
  await second.start();
  assert.equal(secondRequests, 0);
  assert.equal(states.at(-1), "unavailable");
  hidden = true;
  first.stop();
  assert.equal(a.stops, 1);
  await first.start();
  await second.start();
  assert.equal(secondRequests, 1);
  second.stop();
  assert.equal(b.stops, 1);
});

test("closing a pending permission prompt disposes its late tracks before another preview requests", async () => {
  const { claimLocalCameraPreview } = await import("../src/spatial/sceneCameraSession.ts");
  let settle, requests = 0;
  const late = new Track(), live = new Track();
  const first = createSceneCameraSession({ allowed: () => true, claim: claimLocalCameraPreview,
    request: () => new Promise(resolve => { settle = resolve; }), publish: () => {} });
  const second = createSceneCameraSession({ allowed: () => true, claim: claimLocalCameraPreview,
    request: async () => { requests++; return stream(live); }, publish: () => {} });
  const pending = first.start();
  first.stop();
  await second.start();
  assert.equal(requests, 0);
  settle(stream(late));
  await pending;
  assert.equal(late.stops, 1);
  await second.start();
  assert.equal(requests, 1);
  second.stop();
});
