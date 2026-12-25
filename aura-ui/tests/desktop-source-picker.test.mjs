import { createRequire } from "node:module";
import assert from "node:assert/strict";
import test from "node:test";

const { installDesktopSourcePicker, projectChosenTopology } = createRequire(import.meta.url)("../desktop-source-picker.cjs");
const origin = "http://127.0.0.1:15173";
const topology = () => ({ primaryId: 77, activeId: 22, displays: [
  { id: 77, bounds: { x: 0, y: 0, width: 1920, height: 1080 }, scaleFactor: 1.25 },
  { id: 22, bounds: { x: -1280, y: -120, width: 1280, height: 720 }, scaleFactor: 1 },
] });
const monitor = { id: "screen:0:0", name: "Screen A", display_id: "77" };
const thirdParty = { id: "window:12:0", name: "Selected window" };
function fixture(response, dynamic = false) {
  const events = [];
  const frame = { send: (...event) => events.push(event) };
  let handler;
  let listed = 0;
  let shown = 0;
  let visible = true;
  let interactive = true;
  const window = { isDestroyed: () => false, isVisible: () => visible, isFocused: () => true,
    webContents: { mainFrame: frame } };
  const capturer = { async getSources(opts) {
    listed++;
    assert.deepEqual(opts.thumbnailSize, { width: 0, height: 0 });
    assert.equal(opts.fetchWindowIcons, false);
    return [monitor, thirdParty];
  } };
  const dialog = { async showMessageBox(parent, options) {
    shown++;
    assert.equal(parent, window);
    assert.equal(options.defaultId, 0);
    assert.equal(options.cancelId, 0);
    assert.deepEqual(options.buttons, ["İptal", "1. Ekran: Screen A", "2. Pencere: Selected window"]);
    return { response: typeof response === "function" ? response(() => { if (dynamic) interactive = false; else visible = false; }) : response };
  } };
  installDesktopSourcePicker({ setDisplayMediaRequestHandler(fn) { handler = fn; } }, { window: dynamic ? () => interactive ? window : null : window, capturer, dialog, origin, topology });
  return { request: (extra = {}) => new Promise(resolve => handler({
    frame, securityOrigin: origin, userGesture: true, videoRequested: true, audioRequested: false, ...extra
  }, resolve)), counters: () => [listed, shown], events };
}

test("no pixels are requested while listing; only the explicitly selected window is granted", async () => {
  const ui = fixture(2);
  assert.deepEqual(await ui.request(), { video: thirdParty });
  assert.deepEqual(ui.counters(), [1, 1]);
});
test("no user gesture, foreign frame, foreign origin and audio are denied before listing", async () => {
  const ui = fixture(1);
  for (const extra of [{ userGesture: false }, { frame: {} }, { securityOrigin: "https://foreign.invalid" },
    { audioRequested: true }, { videoRequested: false }]) assert.deepEqual(await ui.request(extra), {});
  assert.deepEqual(ui.counters(), [0, 0]);
});
test("cancel and a hidden or deactivated window do not choose a fallback", async () => {
  assert.deepEqual(await fixture(0).request(), {});
  assert.deepEqual(await fixture(hide => { hide(); return 2; }).request(), {});
});

test("only consented frames receive native topology, without source handles", async () => {
  const ui = fixture(1);
  assert.deepEqual(await ui.request(), { video: monitor });
  assert.equal(ui.events.length, 1);
  const [event, data] = ui.events[0];
  assert.equal(event, "aura-selected-source-topology");
  assert.equal(data.surface, "monitor");
  assert.equal(data.activeMonitor, 1);
  assert.equal(data.selectedMonitor, 2);
  assert.deepEqual(data.monitors, [
    { number: 1, x: -1280, y: -120, width: 1280, height: 720, scaleFactor: 1, primary: false },
    { number: 2, x: 0, y: 0, width: 1920, height: 1080, scaleFactor: 1.25, primary: true },
  ]);
  assert.doesNotMatch(JSON.stringify(data), /screen:0:0|display_id|77/);
  const cancel = fixture(0);
  await cancel.request();
  assert.deepEqual(cancel.events, []);
});

test("unknown display association never defaults to the primary monitor", () => {
  const chosen = projectChosenTopology(thirdParty, topology());
  assert.equal(chosen.title, "Selected window");
  assert.equal(chosen.surface, "window");
  assert.equal(chosen.selectedMonitor, null);
  const stale = projectChosenTopology({ ...monitor, display_id: "123" }, topology());
  assert.equal(stale.selectedMonitor, null);
  assert.deepEqual(projectChosenTopology(monitor, { ...topology(), primaryId: 123 }).monitors, []);
});

test("a HUD switched to click-through during selection releases no source or metadata", async () => {
  const ui = fixture(closeControls => { closeControls(); return 2; }, true);
  assert.deepEqual(await ui.request(), {});
  assert.deepEqual(ui.events, []);
  assert.deepEqual(await ui.request(), {});
  assert.deepEqual(ui.counters(), [1, 1]);
});
