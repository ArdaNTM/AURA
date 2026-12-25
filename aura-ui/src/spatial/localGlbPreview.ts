import { Matrix4, Quaternion, Vector3 } from "three";

export const MAX_LOCAL_GLB_BYTES = 4 * 1024 * 1024;
const MAX_JSON = 256 * 1024;
const MAX_TRIANGLES = 150_000;
const DRAW_TRIANGLES = 900;

type Point = [number, number, number];
type RecordValue = Record<string, unknown>;
export type LocalGlbPart = { label: string; totalTriangles: number; points: Point[] };
export type LocalGlbModel = { parts: LocalGlbPart[]; assembly: LocalGlbPart | null };

function bad(): never {
  throw new Error("GLB geçersiz veya desteklenen bağımsız üçgen geometrisi sınırlarının dışında.");
}

function record(value: unknown): RecordValue {
  if (!value || typeof value !== "object" || Array.isArray(value)) bad();
  return value as RecordValue;
}

function uint(value: unknown, limit: number): number {
  if (typeof value !== "number" || !Number.isSafeInteger(value) || value < 0 || value > limit) bad();
  return value;
}

function array(value: unknown, max: number): unknown[] {
  if (!Array.isArray(value) || value.length > max) bad();
  return value;
}

function entry(values: unknown[], index: unknown): RecordValue {
  return record(values[uint(index, values.length - 1)]);
}

const EMISSIVE_METADATA = "KHR_materials_emissive_strength";
const RESOURCE_KEYS = new Set(["uri", "extensionsRequired", "images", "textures", "skins", "animations"]);
function checkLocalJson(value: unknown, level = 0): void {
  if (!value || typeof value !== "object") return;
  if (level > 24) bad();
  for (const [key, val] of Object.entries(value)) {
    if (RESOURCE_KEYS.has(key)) bad();
    // AURA's exporter writes emissive intensity; allow this inert numeric
    // metadata only. No extension handlers or materials are run.
    if (key === "extensionsUsed") {
      if (!Array.isArray(val) || val.length !== 1 || val[0] !== EMISSIVE_METADATA) bad();
    } else if (key === "extensions") {
      const ext = record(val);
      if (Object.keys(ext).length !== 1) bad();
      const scalar = record(ext[EMISSIVE_METADATA]);
      if (Object.keys(scalar).length !== 1 || typeof scalar.emissiveStrength !== "number"
        || !Number.isFinite(scalar.emissiveStrength) || scalar.emissiveStrength < 0) bad();
    }
    checkLocalJson(val, level + 1);
  }
}

// Reads positions and triangle indices directly. No glTF loader, decoder, URL
// resolver or embedded resources are involved. Raw parts and the bounded static
// assembly are separate so a local part can still be inspected by itself.
export function readLocalGlbModel(bytes: ArrayBuffer): LocalGlbModel {
  if (bytes.byteLength < 32 || bytes.byteLength > MAX_LOCAL_GLB_BYTES) bad();
  const data = new DataView(bytes);
  const u32 = (offset: number) => data.getUint32(offset, true);
  if (u32(0) !== 0x46546c67 || u32(4) !== 2 || u32(8) !== bytes.byteLength) bad();
  const jsonSize = u32(12);
  const binHeader = 20 + jsonSize;
  if (!jsonSize || jsonSize > MAX_JSON || jsonSize % 4 || u32(16) !== 0x4e4f534a || binHeader + 8 > bytes.byteLength) bad();
  const binBytes = u32(binHeader);
  const binStart = binHeader + 8;
  if (u32(binHeader + 4) !== 0x004e4942 || binBytes % 4 || binStart + binBytes !== bytes.byteLength) bad();
  let json: unknown;
  try {
    json = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(new Uint8Array(bytes, 20, jsonSize)));
  } catch {
    bad();
  }
  checkLocalJson(json);
  const root = record(json);
  if (record(root.asset).version !== "2.0") bad();
  const buffers = array(root.buffers, 1);
  const views = array(root.bufferViews, 512);
  const accessors = array(root.accessors, 512);
  const meshes = array(root.meshes, 64);
  const size = uint(entry(buffers, 0).byteLength, binBytes);
  if (binBytes - size > 3) bad();

  function span(index: unknown, type: "VEC3" | "SCALAR") {
    const accessor = entry(accessors, index);
    if (accessor.type !== type || "sparse" in accessor || ("normalized" in accessor && accessor.normalized !== false)) bad();
    const view = entry(views, accessor.bufferView);
    if (view.buffer !== 0) bad();
    const component = accessor.componentType;
    const element = type === "VEC3" ? (component === 5126 ? 12 : 0)
      : component === 5125 ? 4 : component === 5123 ? 2 : component === 5121 ? 1 : 0;
    if (!element) bad();
    const viewLength = uint(view.byteLength, size);
    const viewStart = uint(view.byteOffset ?? 0, size);
    const offset = uint(accessor.byteOffset ?? 0, viewLength);
    const count = uint(accessor.count, MAX_TRIANGLES * 3);
    const stride = uint(view.byteStride ?? element, 252);
    const align = type === "VEC3" ? 4 : element;
    if (!count || stride < element || stride % align || (viewStart + offset) % align
      || viewStart + viewLength > size || offset + (count - 1) * stride + element > viewLength) bad();
    if (type === "SCALAR" && "byteStride" in view) bad();
    return { start: binStart + viewStart + offset, count, stride, element };
  }

  let total = 0;
  let totalPositions = 0;
  let ordinal = 0;
  const parts: LocalGlbPart[] = [];
  const byMesh: LocalGlbPart[][] = [];
  for (const item of meshes) {
    const meshParts: LocalGlbPart[] = [];
    byMesh.push(meshParts);
    const mesh = record(item);
    const primitives = array(mesh.primitives, 16);
    for (const item of primitives) {
      if (++ordinal > 64) bad();
      const p = record(item);
      if ((p.mode ?? 4) !== 4 || "targets" in p) bad();
      const pos = span(record(p.attributes).POSITION, "VEC3");
      const idx = "indices" in p ? span(p.indices, "SCALAR") : null;
      const count = idx?.count ?? pos.count;
      if (count < 3 || count % 3) bad();
      const triangles = count / 3;
      total += triangles;
      totalPositions += pos.count;
      if (total > MAX_TRIANGLES || totalPositions > MAX_TRIANGLES * 3) bad();
      function readPoint(k: number): Point {
        const start = pos.start + k * pos.stride;
        return [data.getFloat32(start, true), data.getFloat32(start + 4, true), data.getFloat32(start + 8, true)];
      }
      for (let k = 0; k < pos.count; k++) {
        if (readPoint(k).some(x => !Number.isFinite(x) || Math.abs(x) > 1e9)) bad();
      }
      function vertex(k: number): number {
        if (!idx) return k;
        const start = idx.start + k * idx.stride;
        return idx.element === 4 ? u32(start) : idx.element === 2 ? data.getUint16(start, true) : data.getUint8(start);
      }
      for (let k = 0; k < count; k++) if (vertex(k) >= pos.count) bad();
      const points: Point[] = [];
      const step = Math.ceil(triangles / DRAW_TRIANGLES);
      for (let k = 0; k < triangles; k += step) {
        for (let j = 0; j < 3; j++) points.push(readPoint(vertex(3 * k + j)));
      }
      const name = typeof mesh.name === "string" ? mesh.name.replace(/[\u0000-\u001f\u007f\u202a-\u202e\u2066-\u2069]/g, "").trim().slice(0, 60) : "";
      const part = { label: name ? "Parça " + ordinal + ": " + name : "Parça " + ordinal, totalTriangles: triangles, points };
      parts.push(part);
      meshParts.push(part);
    }
  }
  if (!parts.length) bad();
  return { parts, assembly: assemble(root, byMesh) };
}

export function readLocalGlb(bytes: ArrayBuffer): LocalGlbPart[] {
  return readLocalGlbModel(bytes).parts;
}

function numbers(value: unknown, length: number, abs: number): number[] {
  const values = array(value, length);
  if (values.length !== length) bad();
  return values.map(item => {
    if (typeof item !== "number" || !Number.isFinite(item) || Math.abs(item) > abs) bad();
    return item;
  });
}

function nodeTransform(node: RecordValue): Matrix4 {
  if ("matrix" in node) {
    if ("translation" in node || "rotation" in node || "scale" in node) bad();
    const m = numbers(node.matrix, 16, 1e9);
    if (m[3] !== 0 || m[7] !== 0 || m[11] !== 0 || m[15] !== 1) bad();
    return new Matrix4().fromArray(m);
  }
  const position = new Vector3(...numbers(node.translation ?? [0, 0, 0], 3, 1e9));
  const size = new Vector3(...numbers(node.scale ?? [1, 1, 1], 3, 1e4));
  const q = new Quaternion(...numbers(node.rotation ?? [0, 0, 0, 1], 4, 1.001));
  if (Math.abs(q.lengthSq() - 1) > 0.002 || !size.x || !size.y || !size.z) bad();
  return new Matrix4().compose(position, q.normalize(), size);
}

function assemble(root: RecordValue, meshes: LocalGlbPart[][]): LocalGlbPart | null {
  if (!("scenes" in root)) return null;
  const scenes = array(root.scenes, 16);
  const scene = entry(scenes, root.scene ?? 0);
  const roots = array(scene.nodes ?? [], 128);
  const nodes = array(root.nodes ?? [], 128);
  const visited = new Set<number>();
  const instances: Array<{ part: LocalGlbPart; transform: Matrix4 }> = [];
  let totalTriangles = 0;

  function visit(index: unknown, parent: Matrix4, depth: number) {
    const id = uint(index, nodes.length - 1);
    if (depth > 32 || visited.has(id)) bad(); // Reject cycles and multiple parents.
    visited.add(id);
    const node = entry(nodes, id);
    const transform = new Matrix4().multiplyMatrices(parent, nodeTransform(node));
    if (transform.elements.some(x => !Number.isFinite(x) || Math.abs(x) > 1e9)) bad();
    if ("mesh" in node) {
      for (const part of meshes[uint(node.mesh, meshes.length - 1)]) {
        totalTriangles += part.totalTriangles;
        instances.push({ part, transform });
        if (instances.length > 128 || totalTriangles > MAX_TRIANGLES) bad();
      }
    }
    for (const child of array(node.children ?? [], 128)) visit(child, transform, depth + 1);
  }
  const origin = new Matrix4();
  for (const index of roots) visit(index, origin, 0);
  if (!instances.length) return null;

  const points: Point[] = [];
  const perPart = Math.floor(DRAW_TRIANGLES / instances.length);
  const v = new Vector3();
  for (const { part, transform } of instances) {
    const stride = 3 * Math.ceil(part.points.length / 3 / perPart);
    for (let i = 0; i < part.points.length; i += stride) for (let j = 0; j < 3; j++) {
      const [x, y, z] = part.points[i + j];
      const result = v.set(x, y, z).applyMatrix4(transform).toArray();
      if (result.some(x => !Number.isFinite(x) || Math.abs(x) > 1e9)) bad();
      points.push(result);
    }
  }
  return { label: "Birleşik sahne", totalTriangles, points };
}

type Pixel = readonly [number, number];
export function projectLocalPoints(part: LocalGlbPart, yawDegrees: number, pitchDegrees: number, zoom = 1): Pixel[] {
  if (![yawDegrees, pitchDegrees, zoom].every(Number.isFinite) || zoom < 0.5 || zoom > 2.5) {
    throw new Error("GLB görünümü izinli açı veya yakınlık sınırının dışında.");
  }
  const yaw = Math.PI / 180 * yawDegrees;
  const pitch = Math.PI / 180 * pitchDegrees;
  const cy = Math.cos(yaw), sy = Math.sin(yaw), cp = Math.cos(pitch), sp = Math.sin(pitch);
  const min = [Infinity, Infinity, Infinity], max = [-Infinity, -Infinity, -Infinity];
  for (const point of part.points) for (let i = 0; i < 3; i++) {
    min[i] = Math.min(min[i], point[i]);
    max[i] = Math.max(max[i], point[i]);
  }
  const center = min.map((v, i) => (v + max[i]) * 0.5);
  const scale = 110 * zoom / (Math.hypot(...max.map((v, i) => v - min[i])) || 1);
  return part.points.map(point => {
    const [x, y, z] = point.map((v, i) => (v - center[i]) * scale);
    const rest = -x * sy + z * cy;
    return [Number((160 + x * cy + z * sy).toFixed(2)), Number((100 - y * cp + rest * sp).toFixed(2))];
  });
}
export function localMeshPath(points: readonly Pixel[]): string {
  const coords = points.map(([x, y]) => x.toFixed(2) + " " + y.toFixed(2));
  const commands: string[] = [];
  for (let i = 0; i < coords.length; i += 3) commands.push("M" + coords[i] + "L" + coords[i + 1] + "L" + coords[i + 2] + "Z");
  return commands.join("");
}


export function projectLocalPart(part: LocalGlbPart, yaw: number, pitch: number, zoom = 1): string {
  return localMeshPath(projectLocalPoints(part, yaw, pitch, zoom));
}

/** The union of visible projected triangles, never OS or pointer coordinates. */
export function hitsLocalMesh(points: readonly Pixel[], u: number, v: number): boolean {
  if (!Number.isFinite(u) || !Number.isFinite(v) || u < 0 || u > 1 || v < 0 || v > 1) return false;
  const point: Pixel = [320 * u, 200 * v];
  const side = (a: Pixel, b: Pixel, c: Pixel) =>
    (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  for (let i = 0; i + 2 < points.length; i += 3) {
    const [a, b, c] = [points[i], points[i + 1], points[i + 2]];
    const area = side(a, b, c);
    if (Math.abs(area) < 0.0001) continue;
    const sign = Math.sign(area);
    if (side(a, b, point) * sign >= 0 && side(b, c, point) * sign >= 0 && side(c, a, point) * sign >= 0) return true;
  }
  return false;
}
