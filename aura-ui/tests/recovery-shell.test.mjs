import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import path from "node:path";
import { runInNewContext } from "node:vm";

const read = file => readFileSync(new URL(file, import.meta.url), "utf8");

test("recovery HTML stands on its own with no script, remote asset, or permission API", () => {
  const page = read("../public/recovery.html");
  assert.match(page, /default-src 'none'; style-src 'self'; base-uri 'none'; form-action 'none'/);
  assert.doesNotMatch(page, /<script|<iframe|<form|https?:|\bon\w+\s*=/i);
  assert.match(page, /Verify-AURA\.bat/);
  assert.deepEqual([...page.matchAll(/href="([^"]+)"/g)].map(m => m[1]), ["./aura-recovery.css"]);
  assert.match(read("../src/App.tsx"), /href="\.\/recovery\.html"/);
});

function launch(overrides, inspect) {
  const trace = [];
  let ready, options, openHandler;
  let pickerCalls = 0;
  const handlers = {};
  const app = {
    whenReady: () => ({ then: fn => { ready = fn; } }),
    on() {},
    quit: () => trace.push("quit"),
  };
  class Window {
    constructor(opts) {
      options = opts;
      this.webContents = {
        session: {},
        setWindowOpenHandler(fn) { openHandler = fn; },
        on(name, fn) { handlers[name] = fn; },
      };
    }
    loadFile(file) { trace.push(file); }
    loadURL(url) { trace.push(url); }
    on(event, handler) { handlers[event] = handler; }
  }
  const modules = {
    electron: { app, BrowserWindow: Window, ipcMain: { handle() {} },
      Tray: class { setToolTip() {} setContextMenu() {} },
      nativeImage: { createEmpty() {} }, Menu: { buildFromTemplate() {} } },
    child_process: { spawn: () => { trace.push("subprocess"); return { on() {} }; } },
    path,
    crypto: { randomUUID() {} },
    "./desktop-source-picker.cjs": { installDesktopSourcePicker() { pickerCalls++; } },
  };
  runInNewContext(read("../electron-main.cjs"), {
    require: name => modules[name],
    process: { env: overrides, platform: "win32" },
    __dirname: path.resolve("aura-ui-fixture"),
  });
  ready();
  inspect({ trace, options, handlers, openHandler, pickerCalls });
}

test("desktop recovery wins over HUD and launches only a sandboxed local page without preload", () => {
  for (const [mode, dir] of [["dev", "public"], ["production", "dist"]]) {
    launch({ AURA_UI_RECOVERY: "1", AURA_HUD_MODE: "1", AURA_DESKTOP_MODE: mode }, ({trace, options, handlers, openHandler, pickerCalls}) => {
      assert.deepEqual(trace.map(p => p.split(path.sep).slice(-2).join("/")), [dir + "/recovery.html"]);
      assert.equal(options.webPreferences.sandbox, true);
      assert.equal(options.webPreferences.nodeIntegration, false);
      assert.equal(options.webPreferences.preload, undefined);
      assert.equal(pickerCalls, 0);
      assert.equal(openHandler().action, "deny");
      let blocked = false;
      handlers["will-navigate"]({ preventDefault() { blocked = true; } });
      assert.equal(blocked, true);
      handlers.closed();
      assert.equal(trace.at(-1), "quit");
    });
  }
});

test("normal launch remains unchanged when recovery is omitted or set to 0", () => {
  for (const env of [{}, { AURA_UI_RECOVERY: "0" }]) {
    launch(env, ({ trace, options, pickerCalls }) => {
      assert.deepEqual(trace, ["subprocess", "http://127.0.0.1:5173"]);
      assert.equal(pickerCalls, 1);
      assert.match(options.webPreferences.preload, /electron-preload\.cjs$/);
    });
  }
});
