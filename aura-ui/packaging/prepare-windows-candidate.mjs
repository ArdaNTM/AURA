import { copyFile, cp, lstat, mkdir, readdir, readFile, realpath, writeFile } from "node:fs/promises";
import { createHash } from "node:crypto";
import path from "node:path";
import { fileURLToPath } from "node:url";

const ui = fileURLToPath(new URL("../", import.meta.url));
const destination = process.argv[2];
if (!destination || !path.isAbsolute(destination)) throw new Error("Expected an absolute new staging directory");
await mkdir(destination); // Do not replace, delete or repackage an existing install.
const root = await realpath(destination);
const stage = path.join(root, "app");
await mkdir(stage);
const pkg = JSON.parse(await readFile(path.join(ui, "package.json"), "utf8"));
const lock = JSON.parse(await readFile(path.join(ui, "package-lock.json"), "utf8"));
const manifest = {
  name: "aura-windows-test-candidate", version: pkg.version, private: true,
  description: "Isolated unsigned AURA Windows test candidate", author: "AURA",
  main: "installed-candidate.cjs", dependencies: { vite: lock.packages["node_modules/vite"].version },
};
await writeFile(path.join(stage, "package.json"), JSON.stringify(manifest, null, 2));
await writeFile(path.join(root, "package.json"), JSON.stringify({
  name: "aura-windows-candidate-build", version: pkg.version, private: true, author: "AURA",
  description: "Isolated unsigned AURA Windows test candidate", devDependencies: { electron: pkg.devDependencies.electron },
}, null, 2) + "\n");
const reachable = new Map();
function resolveLock(parent, dependency) {
  let current = parent;
  while (current) {
    const candidate = current + "/node_modules/" + dependency;
    if (lock.packages[candidate]) return candidate;
    const index = current.lastIndexOf("/node_modules/");
    current = index < 0 ? "" : current.slice(0, index);
  }
  return "node_modules/" + dependency;
}
async function keep(name, optional = false) {
  if (reachable.has(name)) return;
  const entry = lock.packages[name];
  if (!entry || entry.link || !entry.version) throw new Error("Unpinned package: " + name);
  const pkgFile = path.join(ui, name, "package.json");
  let installed;
  try { installed = JSON.parse(await readFile(pkgFile, "utf8")); }
  catch (error) { if (optional && error.code === "ENOENT") return; throw error; }
  if (installed.version !== entry.version) throw new Error("Runtime must match repository package lock: " + name);
  reachable.set(name, entry);
  for (const dependency of Object.keys(entry.dependencies ?? {})) {
    if (!(dependency in (entry.optionalDependencies ?? {}))) await keep(resolveLock(name, dependency));
  }
  for (const dependency of Object.keys(entry.optionalDependencies ?? {})) {
    await keep(resolveLock(name, dependency), true);
  }
}
await keep("node_modules/vite");
for (const name of reachable.keys()) {
  await mkdir(path.dirname(path.join(stage, name)), { recursive: true });
  await cp(path.join(ui, name), path.join(stage, name), {
    recursive: true, dereference: false, errorOnExist: true, force: false,
    filter: source => source === path.join(ui, name) || path.basename(source) !== "node_modules",
  });
}
await cp(path.join(ui, "dist"), path.join(stage, "dist"), { recursive: true, errorOnExist: true, force: false });
for (const file of ["electron-main.cjs", "electron-preload.cjs", "loopback-preview.mjs", "desktop-source-picker.cjs"]) {
  await copyFile(path.join(ui, file), path.join(stage, file));
}
await copyFile(path.join(ui, "packaging", "installed-candidate.cjs"), path.join(stage, "installed-candidate.cjs"));
const handRuntime = path.join(stage, "hand-runtime");
await mkdir(handRuntime);
for (const name of ["plugin.mjs", "verified-assets.mjs", "worker.mjs", "scene-worker.mjs"]) {
  await copyFile(path.join(ui, "hand-runtime", name), path.join(handRuntime, name));
}
await copyFile(path.join(ui, "src", "spatial", "handRgbGeometry.mjs"), path.join(handRuntime, "handRgbGeometry.mjs"));
await copyFile(path.join(ui, "..", "scripts", "offline-hand-asset-pins.json"), path.join(handRuntime, "offline-hand-asset-pins.json"));

const files = [];
async function inventory(dir, prefix = "") {
  for (const entry of (await readdir(dir)).sort()) {
    if (entry === ".bin" || entry === ".package-lock.json" || entry === "package-lock.json" || entry === "candidate-files.json") continue;
    const name = prefix + entry;
    const filename = path.join(dir, entry);
    const stat = await lstat(filename);
    if (stat.isDirectory()) await inventory(filename, name + "/");
    else if (stat.isFile()) files.push({ name, sha256: createHash("sha256").update(await readFile(filename)).digest("hex") });
    else throw new Error("Unexpected candidate entry: " + name);
  }
}
// Builder can omit documentation or normalize node_modules metadata. Keep the
// independently checked application payload distinct from dependency packaging.
for (const entry of ["dist", "hand-runtime"]) await inventory(path.join(stage, entry), entry + "/");
for (const name of ["package.json", "installed-candidate.cjs", "electron-main.cjs", "electron-preload.cjs", "loopback-preview.mjs", "desktop-source-picker.cjs"]) {
  files.push({ name, sha256: createHash("sha256").update(await readFile(path.join(stage, name))).digest("hex") });
}
await writeFile(path.join(stage, "candidate-files.json"), JSON.stringify({ schema: "aura-windows-candidate-v1", files }, null, 2) + "\n");
await writeFile(path.join(root, "electron-builder.json"), JSON.stringify({
  appId: "dev.aura.windows-test-candidate", productName: "AURA Windows Test Adayı",
  executableName: "AURA-Windows-Test-Candidate", electronVersion: pkg.devDependencies.electron,
  directories: { app: stage, output: path.join(root, "output") },
  files: ["dist/**/*", "hand-runtime/**/*", "*.cjs", "*.mjs", "candidate-files.json", "package.json"],
  asar: false, npmRebuild: false, publish: null, forceCodeSigning: false,
  win: { target: [{ target: "nsis", arch: ["x64"] }], signAndEditExecutable: false },
  nsis: {
    oneClick: false, perMachine: false, allowElevation: false, allowToChangeInstallationDirectory: true,
    createDesktopShortcut: false, createStartMenuShortcut: false, runAfterFinish: false, deleteAppDataOnUninstall: false,
    artifactName: "AURA-Windows-Test-Candidate-Setup.${ext}",
  },
}, null, 2) + "\n");
console.log(`Prepared ${files.length} application files for an isolated NSIS test package.`);
