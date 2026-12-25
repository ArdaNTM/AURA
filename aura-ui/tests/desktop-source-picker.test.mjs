import { createRequire } from "node:module";
import assert from "node:assert/strict";
import test from "node:test";

const { installDesktopSourcePicker } = createRequire(import.meta.url)("../desktop-source-picker.cjs");
const origin = "http://127.0.0.1:15173";
const frame = {};
const monitor = { id: "screen:0:0", name: "Screen A" };
const thirdParty = { id: "window:12:0", name: "Selected window" };
function fixture(response) {
  let handler;
  let listed = 0;
  let shown = 0;
  let visible = true;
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
    return { response: typeof response === "function" ? response(() => { visible = false; }) : response };
  } };
  installDesktopSourcePicker({ setDisplayMediaRequestHandler(fn) { handler = fn; } }, { window, capturer, dialog, origin });
  return { request: (extra = {}) => new Promise(resolve => handler({
    frame, securityOrigin: origin, userGesture: true, videoRequested: true, audioRequested: false, ...extra
  }, resolve)), counters: () => [listed, shown] };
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
