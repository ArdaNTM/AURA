import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";
import test from "node:test";

const candidates = {
  module: "ort.wasm.min.mjs", glue: "ort-wasm-simd-threaded.mjs", wasm: "ort-wasm-simd-threaded.wasm",
  palm: "palm_detection_mediapipe_2023feb.onnx", landmarks: "handpose_estimation_mediapipe_2023feb.onnx",
};

test("packaged hand runtime reads only its locked pins and local folder; default and tampering stay disabled", async () => {
  const root = await mkdtemp(join(tmpdir(), "aura-hand-inst-test-"));
  try {
    const installed = join(root, "hand-runtime"), assets = join(root, "opt-in");
    await mkdir(installed);
    await mkdir(assets);
    for (const name of ["plugin.mjs", "verified-assets.mjs", "worker.mjs", "scene-worker.mjs"]) {
      await cp(new URL("../hand-runtime/" + name, import.meta.url), join(installed, name));
    }
    await cp(new URL("../src/spatial/handRgbGeometry.mjs", import.meta.url), join(installed, "handRgbGeometry.mjs"));
    const pins = {};
    for (const [label, name] of Object.entries(candidates)) {
      const fixture = Buffer.from("static-test-bytes-" + label);
      await writeFile(join(assets, name), fixture);
      pins[label] = [name, fixture.length, createHash("sha256").update(fixture).digest("hex")];
    }
    await writeFile(join(installed, "offline-hand-asset-pins.json"), JSON.stringify({
      schema: "aura.offline-hand-assets.v1", runtime: { module: pins.module, glue: pins.glue, wasm: pins.wasm },
      models: [{ role: "palm", file: pins.palm }, { role: "landmarks", file: pins.landmarks }],
    }));
    const { handRuntimeMiddleware, PREFIX } = await import(pathToFileURL(join(installed, "plugin.mjs")).href);
    const ask = (handler, file, headers = { host: "127.0.0.1:15173", "sec-fetch-site": "same-origin" }) => {
      const report = {};
      handler({ url: PREFIX + file, method: "GET", headers }, {
        writeHead(code, responseHeaders) { Object.assign(report, { code, responseHeaders }); return this; },
        end(bytes) { report.bytes = bytes; },
      }, () => { report.next = true; });
      return report;
    };
    const installedOptions = { installed: true };
    assert.equal(ask(handRuntimeMiddleware(15173, undefined, installedOptions), "scene-worker.mjs").code, 404);
    const live = handRuntimeMiddleware(15173, assets, installedOptions);
    const worker = ask(live, "scene-worker.mjs");
    assert.equal(worker.code, 200);
    assert.deepEqual(worker.bytes, await readFile(join(installed, "scene-worker.mjs")));
    assert.match(worker.responseHeaders["Content-Security-Policy"], /connect-src 'none'; worker-src 'none'/);
    assert.match(worker.responseHeaders["Permissions-Policy"], /camera=\(\), microphone=\(\)/);
    assert.equal(ask(live, "palm.onnx").bytes.toString(), "static-test-bytes-palm");
    assert.equal(ask(live, "../package.json").code, 404);
    assert.equal(ask(live, "palm.onnx", { host: "127.0.0.1:15173", "sec-fetch-site": "same-site" }).code, 403);
    await writeFile(join(assets, candidates.palm), "static-test-bytes-fake");
    assert.equal(ask(handRuntimeMiddleware(15173, assets, installedOptions), "palm.onnx").code, 404);
    assert.equal(ask(live, "palm.onnx").bytes.toString(), "static-test-bytes-palm");
  } finally { await rm(root, { force: true, recursive: true }); }
});
