import { createHash } from "node:crypto";
import { closeSync, fstatSync, lstatSync, openSync, readFileSync, readSync } from "node:fs";
import path from "node:path";

export function readHandPins(pinFile) {
  const pins = JSON.parse(readFileSync(pinFile, "utf8"));
  if (pins.schema !== "aura.offline-hand-assets.v1" || !pins.runtime ||
      !Array.isArray(pins.models) || pins.models.length !== 2 ||
      pins.models[0].role !== "palm" || pins.models[1].role !== "landmarks") {
    throw new Error("Unrecognized offline hand asset set");
  }
  return pins;
}

export function readVerifiedAsset(folder, pin) {
  const [filename, bytes, sha] = pin;
  if (typeof filename !== "string" || !/^[a-zA-Z0-9._-]+$/.test(filename) ||
      filename === "." || filename === ".." || !Number.isInteger(bytes) || bytes < 1 ||
      bytes > 16 * 1024 * 1024 || !/^[a-f0-9]{64}$/.test(sha)) throw new Error("Invalid pin");
  const file = path.join(folder, filename);
  const info = lstatSync(file);
  if (!info.isFile() || info.nlink !== 1 || info.size !== bytes) throw new Error("Unverified asset");
  const content = Buffer.alloc(bytes);
  const fd = openSync(file, "r");
  try {
    const opened = fstatSync(fd);
    if (!opened.isFile() || opened.ino !== info.ino || opened.dev !== info.dev || opened.size !== bytes) {
      throw new Error("Unverified asset");
    }
    let written = 0;
    while (written < bytes) {
      const n = readSync(fd, content, written, bytes - written, written);
      if (n === 0) throw new Error("Unverified asset");
      written += n;
    }
    if (readSync(fd, Buffer.alloc(1), 0, 1, bytes) !== 0 ||
        createHash("sha256").update(content).digest("hex") !== sha) throw new Error("Unverified asset");
  } finally {
    closeSync(fd);
  }
  return content;
}
