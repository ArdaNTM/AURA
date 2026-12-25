import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createLiveSceneGrab, createLiveSceneZoom, sampleGestureFrame } from "../src/spatial/liveSceneHand.ts";
import { createOfflineSceneHandSession } from "../src/spatial/offlineSceneHandSession.ts";

const hand = (x, gap = .035, confidence = .95) => ({
  confidence, thumb: { x: x - gap / 2, y: .5 }, index: { x: x + gap / 2, y: .5 },
});
test("three close frames select once; rotation is bounded and lost hands need rearming", () => {
  const events = [];
  const ctrl = createLiveSceneGrab(change => events.push(change));
  ctrl.consume([hand(.5, .15)]);
  ctrl.consume([hand(.5)]);
  ctrl.consume([hand(.5)]);
  assert.equal(events.length, 0);
  ctrl.consume([hand(.5)]);
  assert.deepEqual(events[0], { selection: { x: .5, y: .5 }, yaw: 0, pitch: 0, lost: false });
  ctrl.consume([hand(.60)]);
  assert.deepEqual(events[1], { selection: null, yaw: .13, pitch: 0, lost: false });
  ctrl.consume([]);
  ctrl.consume([hand(.8)]);
  ctrl.consume([hand(.8)]);
  ctrl.consume([hand(.8), hand(.4)]);
  ctrl.consume([hand(.8, .03, .79)]);
  ctrl.consume([hand(.8)]);
  assert.equal(events.length, 2);
});

test("capture clamps the RGB budget, wipes the canvas and clears frame bytes on disposal", () => {
  const trace = [];
  let rgba;
  const canvas = {
    getContext(type, options) {
      assert.equal(type, "2d"); assert.deepEqual(options, { alpha: false, willReadFrequently: true });
      return {
        drawImage: (...args) => trace.push(args),
        getImageData: (_x,_y,w,h) => {
          rgba = new Uint8ClampedArray(w*h*4).fill(17);
          return { data: rgba };
        },
      };
    },
  };
  const video = { videoWidth: 1920, videoHeight: 1080, readyState: 2 };
  const frame = sampleGestureFrame(video, () => canvas);
  assert.deepEqual(trace, [[video, 0, 0, 384, 216]]);
  assert.equal(canvas.width * canvas.height, 0);
  assert.equal(frame.rgb.byteLength, 384 * 216 * 3);
  assert.equal(new Uint8Array(frame.rgb)[0], 17);
  assert.equal(rgba[0], 0);
  frame.close();
  assert.equal(new Uint8Array(frame.rgb)[0], 0);
  assert.equal(sampleGestureFrame({ ...video, readyState: 1 }, () => assert.fail()), null);
});

test("camera and gestures are separate clicks, stop removes the inference session", () => {
  const panel = readFileSync(new URL("../src/components/SceneCameraPreview.tsx", import.meta.url), "utf8");
  assert.match(panel, /else void lifecycle\.current\?\.start\(\)/);
  assert.match(panel, /else void startTracking\(\)/);
  assert.match(panel, /if \(next !== "live"\) stopTracking\(\)/);
  assert.match(panel, /detector\.stop\(\); clearTimeout\(timer\); control\.reset\(\)/);
  const scene = readFileSync(new URL("../src/components/DynamicHologram3D.tsx", import.meta.url), "utf8");
  assert.match(scene, /onGesture=\{change => \{ applyHandPreview\.current\(change\); \}\}/);
});

test("two-hand zoom calibrates, clamps changes and never uses stale calibration after loss", () => {
  const commands = [];
  const ctrl = createLiveSceneZoom(delta => commands.push(delta));
  const pair = spread => [hand(.5 - spread / 2), hand(.5 + spread / 2)];
  for (const spread of [.22, .31, .3, .31]) ctrl.consume(pair(spread));
  assert.deepEqual(commands, []);
  ctrl.consume(pair(.32).reverse());
  assert.deepEqual(commands, []);
  ctrl.consume(pair(.5));
  assert.deepEqual(commands, [-.18]);
  ctrl.consume([hand(.45)]); // track loss must not produce compensating zoom
  ctrl.consume(pair(.5));
  ctrl.consume(pair(.5));
  ctrl.consume(pair(.5).reverse());
  assert.deepEqual(commands, [-.18]);
  ctrl.consume(pair(.26));
  assert.deepEqual(commands, [-.18, .18]);
  ctrl.consume([hand(.3, .03, .79), hand(.6)]);
  ctrl.consume(pair(.63));
  assert.equal(commands.length, 2);
});

test("zoom stays within the scene and cannot run in parallel with single-hand control", () => {
  const panel = readFileSync(new URL("../src/components/SceneCameraPreview.tsx", import.meta.url), "utf8");
  assert.match(panel, /gestureMode === "zoom"\s*\? createLiveSceneZoom/);
  assert.match(panel, /disabled=\{gesture === "starting" \|\| gesture === "live"\}/);
  const scene = readFileSync(new URL("../src/components/DynamicHologram3D.tsx", import.meta.url), "utf8");
  assert.match(scene, /onZoom=\{delta => \{ applySceneZoom\.current\(delta\); \}\}/);
});

test("synthetic detector results drive scene zoom only during an active session", async () => {
  const commands = [];
  const ctrl = createLiveSceneZoom(delta => commands.push(delta));
  const encode = (x) => ({ confidence: .9, points: Array.from({ length: 21 }, () => [x, .5]) });
  let spread = .3;
  const session = createOfflineSceneHandSession({
    allowed: () => true,
    detect: async () => ({ schema: "aura.offline-hand-observations.v1", hands: spread === 0 ? [] :
      [encode(.5 - spread / 2), encode(.5 + spread / 2)] }),
    publish: ctrl.consume,
  });
  const frame = () => ({ close() {} });
  assert.equal(await session.submit(frame(), 0), false);
  assert.equal(session.start(), true);
  for (const t of [0, 100, 200]) assert.equal(await session.submit(frame(), t), true);
  spread = .55;
  await session.submit(frame(), 300);
  assert.deepEqual(commands, [-.18]);
  spread = 0;
  await session.submit(frame(), 400);
  spread = .4;
  await session.submit(frame(), 500);
  session.stop();
  await session.submit(frame(), 600);
  assert.deepEqual(commands, [-.18]);
});

test("the viewer opt-in emits a cursor without selecting until pinch, then releases explicitly", () => {
  const events = [];
  const control = createLiveSceneGrab(change => events.push(change), true);
  control.consume([hand(.4, .14)]);
  assert.ok(Math.abs(events[0].pointing.x - .47) < 1e-10);
  assert.equal(events[0].selection, null);
  for (let i = 0; i < 3; i++) control.consume([hand(.4)]);
  assert.deepEqual(events[1].selection, { x: .4, y: .5 });
  control.consume([hand(.43)]);
  assert.ok(events[2].yaw > 0);
  control.consume([hand(.43, .14)]);
  assert.equal(events[3].released, true);
  assert.equal(events[3].lost, false);
  control.consume([]);
  assert.equal(events[4].lost, true);
  assert.equal(events[4].pointing, null);
  assert.equal(events[4].yaw, 0);
});

test("real GLB preview uses only scene-local pointer and memoized projection angles", () => {
  const source = readFileSync(new URL("../src/components/LocalGlbPreview.tsx", import.meta.url), "utf8");
  assert.match(source, /<SceneCameraPreview onGesture=\{handleGesture\} reportPointer onTrackingStop=\{clearGesture\}/);
  assert.match(source, /if \(!activeGrab\.current\) return/);
  assert.match(source, /pointer\.x \* 320/);
  assert.match(source, /onZoom=\{delta/);
  assert.doesNotMatch(source, /screenX|ipcRenderer|sendInput|executeTool/);
});

test("jitter does not rotate, low confidence releases, and a discontinuity cannot jump the model", () => {
  const events = [];
  const ctrl = createLiveSceneGrab(change => {
    if (change.selection || change.lost || change.yaw || change.pitch) events.push(change);
  }, true);
  for (let i = 0; i < 3; i++) ctrl.consume([hand(.5)]);
  for (const x of [.503, .497, .504, .495, .501, .503]) ctrl.consume([hand(x)]);
  assert.equal(events.length, 1);
  ctrl.consume([hand(.62)]);
  assert.ok(events[1].yaw > 0 && events[1].yaw <= .13);
  ctrl.consume([hand(.89)]);
  assert.equal(events[2].lost, true);
  ctrl.consume([hand(.8, .035, .83)]);
  ctrl.consume([hand(.8)]);
  ctrl.consume([hand(.8)]);
  assert.equal(events.length, 3);
  ctrl.consume([hand(.8)]);
  assert.ok(events[3].selection);
  ctrl.consume([hand(.8, .035, .81)]);
  assert.equal(events[4].lost, true);
});
