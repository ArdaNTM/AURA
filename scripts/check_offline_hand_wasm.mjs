/** Development-only WASM graph compatibility proof; no camera or browser network configuration. */
import { lstatSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { readHandPins, readVerifiedAsset } from "../aura-ui/hand-runtime/verified-assets.mjs";

export { readVerifiedAsset };
export const { runtime, models } = readHandPins(new URL("./offline-hand-asset-pins.json", import.meta.url));

export function onlyLoopback(devices, ipv4, ipv6) {
  const deviceRows = devices.trimEnd().split("\n").slice(2);
  return deviceRows.length === 1 && deviceRows[0].split(":")[0].trim() === "lo" &&
    ipv4.trimEnd().split("\n").slice(1).length === 0 &&
    ipv6.trim().split("\n").filter(Boolean).every(row => row.trim().split(/\s+/).at(-1) === "lo");
}

export function requireRouteFree() {
  if (process.platform !== "linux") throw new Error("Linux isolation required");
  let ipv6;
  try { ipv6 = readFileSync("/proc/net/ipv6_route", "ascii"); } catch (error) {
    if (error.code !== "ENOENT") throw error;
    ipv6 = "";
  }
  if (!onlyLoopback(readFileSync("/proc/net/dev", "ascii"), readFileSync("/proc/net/route", "ascii"), ipv6)) {
    throw new Error("Route-free workspace required");
  }
}

async function run(runtimeFolder, modelFolder) {
  requireRouteFree();
  if (![runtimeFolder, modelFolder].every(dir => lstatSync(dir).isDirectory())) throw new Error("Invalid local folder");
  for (const key of ["module", "glue"]) readVerifiedAsset(runtimeFolder, runtime[key]);
  const wasmBinary = readVerifiedAsset(runtimeFolder, runtime.wasm);
  const assets = models.map(spec => readVerifiedAsset(modelFolder, spec.file));

  const fetchBefore = globalThis.fetch;
  globalThis.fetch = () => { throw new Error("Fetch is disabled in this proof"); };
  try {
    const ort = await import(pathToFileURL(path.resolve(runtimeFolder, runtime.module[0])).href);
    if (ort.env.versions.web !== "1.22.0") throw new Error("Unverified package version");
    ort.env.wasm.numThreads = 1;
    ort.env.wasm.proxy = false;
    ort.env.wasm.wasmBinary = wasmBinary;
    const verified = {};
    for (const [i, spec] of models.entries()) {
      const session = await ort.InferenceSession.create(assets[i], { executionProviders: ["wasm"] });
      try {
        if (session.inputNames.length !== 1 || session.inputNames[0] !== "input_1" ||
            session.outputNames.length !== spec.outputs.length) throw new Error("Unexpected graph name");
        const side = spec.side;
        const frame = new ort.Tensor("float32", new Float32Array(side * side * 3), [1, side, side, 3]);
        const out = await session.run({ input_1: frame });
        for (const [position, dims] of spec.outputs.entries()) {
          const key = position ? `Identity_${position}` : "Identity";
          const value = out[key];
          if (!value || value.type !== "float32" || value.dims.join() !== dims.join() ||
              !value.data.every(Number.isFinite)) throw new Error("Unexpected graph output");
          if (position === 1 && !value.data.every(n => n < spec.blankLimit)) throw new Error("Blank signal");
        }
        verified[spec.role] = "verified";
      } finally {
        await session.release();
      }
    }
    return { schema: "aura.offline-hand-wasm-smoke.v1", engine: "onnxruntime-web-wasm-1.22.0",
      host: "node-linux-route-free", synthetic_inputs: true, models: verified,
      browser_verified: false, windows_verified: false, live_camera_used: false };
  } finally {
    globalThis.fetch = fetchBefore;
  }
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    if (process.argv.length !== 4) throw new Error("Two local folders required");
    console.log(JSON.stringify(await run(process.argv[2], process.argv[3]), null, 2));
  } catch {
    console.error("Offline WebAssembly hand model check unavailable or failed.");
    process.exitCode = 1;
  }
}
