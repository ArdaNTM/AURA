import type { ParametricPrototype } from "../api/client";

export const PROTOTYPE_GLB_TYPE = "model/gltf-binary";

function linearColor(hex: string): number[] {
  return [1, 3, 5].map(i => {
    const channel = parseInt(hex.slice(i, i + 2), 16) / 255;
    return channel <= 0.04045 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4;
  });
}

/** Self-contained visual mesh; no URL, external file, or machine instructions. */
export function encodeParametricGlb(model: ParametricPrototype): ArrayBuffer {
  const validShape = model.shape === "kutu" || model.shape === "silindir";
  if (!validShape || model.physically_validated !== false || model.manufacturing_approved !== false
      || !/^#[0-9a-f]{6}$/i.test(model.display_color)) throw new Error("Geçerli AURA prototipi gerekli.");
  const { vertices_mm: vertices, triangles } = model;
  if (!Array.isArray(vertices) || !Array.isArray(triangles) || vertices.length < 4 || vertices.length > 600
      || triangles.length < 4 || triangles.length > 2048) throw new Error("Model boyutu geçersiz.");
  const points = vertices.map(point => {
    if (!Array.isArray(point) || point.length !== 3 ||
        !point.every(v => Number.isFinite(v) && Math.abs(v) <= 500)) throw new Error("Geçersiz model noktası.");
    // Core is Z up, millimetres. glTF uses Y up and metres.
    return [point[0] / 1000, point[2] / 1000, -point[1] / 1000].map(Math.fround);
  });
  const indices = triangles.flatMap(triangle => {
    if (!Array.isArray(triangle) || triangle.length !== 3 || new Set(triangle).size !== 3 ||
        triangle.some(i => !Number.isInteger(i) || i < 0 || i >= points.length)) throw new Error("Geçersiz model yüzü.");
    return triangle;
  });
  const positionBytes = points.length * 12;
  const indexBytes = indices.length * 2;
  const unpadded = positionBytes + indexBytes;
  const bound = (project: (...values: number[]) => number) => [0, 1, 2].map(axis => project(...points.map(p => p[axis])));
  const metadata = {
    asset: { version: "2.0", generator: "AURA Local Prototype Viewer" },
    scene: 0, scenes: [{ nodes: [0] }], nodes: [{ mesh: 0 }],
    buffers: [{ byteLength: unpadded }],
    bufferViews: [
      { buffer: 0, byteLength: positionBytes, target: 34962 },
      { buffer: 0, byteOffset: positionBytes, byteLength: indexBytes, target: 34963 },
    ],
    accessors: [
      { bufferView: 0, componentType: 5126, count: points.length, type: "VEC3",
        min: bound(Math.min), max: bound(Math.max) },
      { bufferView: 1, componentType: 5123, count: indices.length, type: "SCALAR" },
    ],
    meshes: [{ name: model.shape, primitives: [{ attributes: { POSITION: 0 }, indices: 1, material: 0 }],
      extras: { manufacturing_approved: false, physically_validated: false } }],
    materials: [{ name: "AURA visual only", pbrMetallicRoughness: {
      baseColorFactor: [...linearColor(model.display_color), 1], metallicFactor: 0, roughnessFactor: 0.85,
    } }],
  };
  const json = new TextEncoder().encode(JSON.stringify(metadata));
  const align = (n: number) => Math.ceil(n / 4) * 4;
  const jsonSize = align(json.length), binSize = align(unpadded);
  const buffer = new ArrayBuffer(28 + jsonSize + binSize);
  const view = new DataView(buffer);
  view.setUint32(0, 0x46546c67, true);
  view.setUint32(4, 2, true);
  view.setUint32(8, buffer.byteLength, true);
  view.setUint32(12, jsonSize, true);
  view.setUint32(16, 0x4e4f534a, true);
  const jsonBytes = new Uint8Array(buffer, 20, jsonSize);
  jsonBytes.fill(0x20);
  jsonBytes.set(json);
  const binHeader = 20 + jsonSize, start = binHeader + 8;
  view.setUint32(binHeader, binSize, true);
  view.setUint32(binHeader + 4, 0x004e4942, true);
  points.flat().forEach((value, i) => view.setFloat32(start + i * 4, value, true));
  indices.forEach((value, i) => view.setUint16(start + positionBytes + i * 2, value, true));
  return buffer;
}
