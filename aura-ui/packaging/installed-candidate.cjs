"use strict";

const { createHash } = require("node:crypto");
const { existsSync, lstatSync, readdirSync, readFileSync, realpathSync, mkdirSync, mkdtempSync } = require("node:fs");
const path = require("node:path");

function verifyInstalledFiles(root) {
  const resolvedRoot = realpathSync(root);
  const manifest = JSON.parse(readFileSync(path.join(root, "candidate-files.json"), "utf8"));
  if (manifest.schema !== "aura-windows-candidate-v1" || !Array.isArray(manifest.files) ||
      !["dist/index.html", "electron-main.cjs", "electron-preload.cjs", "loopback-preview.mjs",
        "installed-candidate.cjs", "desktop-source-picker.cjs", "package.json",
        "hand-runtime/plugin.mjs", "hand-runtime/verified-assets.mjs", "hand-runtime/worker.mjs",
        "hand-runtime/scene-worker.mjs", "hand-runtime/handRgbGeometry.mjs",
        "hand-runtime/offline-hand-asset-pins.json"].every(name => manifest.files.some(entry => entry.name === name))) {
    throw new Error("AURA candidate inventory missing or invalid.");
  }
  const names = new Set();
  const exactNames = new Set();
  for (const { name, sha256 } of manifest.files) {
    if (typeof name !== "string" || !/^[a-zA-Z0-9._/-]+$/.test(name) ||
        name.split("/").some(part => !part || part === "." || part === "..") ||
        names.has(name.toLowerCase()) || !/^[0-9a-f]{64}$/.test(sha256)) {
      throw new Error("AURA candidate inventory entry invalid.");
    }
    names.add(name.toLowerCase());
    exactNames.add(name);
    const filename = path.join(root, ...name.split("/"));
    if (!existsSync(filename) || !lstatSync(filename).isFile() ||
        path.relative(resolvedRoot, realpathSync(filename)) !== path.relative(root, filename) ||
        createHash("sha256").update(readFileSync(filename)).digest("hex") !== sha256) {
      throw new Error("AURA candidate file missing or changed: " + name);
    }
  }
  function checkInventory(directory, prefix) {
    for (const entry of readdirSync(directory)) {
      const current = path.join(directory, entry);
      const relative = prefix + entry;
      const info = lstatSync(current);
      if (info.isDirectory()) checkInventory(current, relative + "/");
      else if (!info.isFile() || !exactNames.has(relative)) {
        throw new Error("Unlisted or nonregular candidate payload: " + relative);
      }
    }
  }
  for (const segment of ["dist", "hand-runtime"]) checkInventory(path.join(root, segment), segment + "/");
}

if (require.main === module) {
  let app;
  try {
    verifyInstalledFiles(__dirname);
  } catch (error) {
    console.error(error.message);
    // Machine-readable code for install acceptance; never load the renderer.
    process.exit(37);
  }
  if (process.argv.includes("--verify-only")) process.exit(0);
  ({ app } = require("electron"));
  void (async () => {
    const parent = process.env.AURA_CANDIDATE_ROOT;
    const token = process.env.AURA_API_BEARER_TOKEN;
    const corePort = Number(process.env.AURA_CORE_PORT);
    const uiPort = Number(process.env.AURA_UI_PORT);
    if (!parent || !path.isAbsolute(parent) || !token ||
        ![corePort, uiPort].every(v => Number.isInteger(v) && v >= 1024 && v <= 65535) ||
        corePort === uiPort) {
      throw new Error("Ayrı aday profil yolu, iki farklı loopback portu ve test Core yetkisi gerekiyor.");
    }
    mkdirSync(parent, { recursive: true });
    const profile = mkdtempSync(path.join(realpathSync(parent), "aura-candidate-"));
    mkdirSync(path.join(profile, "session"));
    app.setPath("userData", profile);
    app.setPath("sessionData", path.join(profile, "session"));
    const { preview } = await import("vite");
    const { localLoopbackOptions } = await import("./loopback-preview.mjs");
    const { guard, proxy } = localLoopbackOptions(uiPort, corePort, token);
    const { auraLocalHandRuntime } = await import("./hand-runtime/plugin.mjs");
    const hand = auraLocalHandRuntime(uiPort, process.env.AURA_HAND_WORKER_ASSET_DIR, { installed: true });
    const server = await preview({
      configFile: false, root: __dirname, plugins: [guard, hand],
      preview: { host: "127.0.0.1", port: uiPort, strictPort: true, proxy },
    });
    delete process.env.AURA_API_BEARER_TOKEN;
    Object.assign(process.env, {
      AURA_CANDIDATE_PROFILE: profile,
      AURA_DESKTOP_MODE: "windows-candidate",
      AURA_HUD_MODE: "0",
      AURA_UI_RECOVERY: "0",
    });
    app.once("before-quit", () => {
      server.httpServer.closeAllConnections();
      server.httpServer.close();
    });
    require("./electron-main.cjs");
  })().catch(error => {
    require("electron").dialog.showErrorBox("AURA Windows Test Adayı", error.message);
    app.exit(1);
  });
}

module.exports = { verifyInstalledFiles };
