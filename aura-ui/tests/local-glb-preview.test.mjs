import test from "node:test";
import assert from "node:assert/strict";
import { readLocalGlb, readLocalGlbModel, projectLocalPart } from "../src/spatial/localGlbPreview.ts";

function fixture(change = () => {}, update = () => {}) {
  const root = {
    asset: { version: "2.0" },
    buffers: [{ byteLength: 42 }],
    bufferViews: [{ buffer: 0, byteLength: 36 }, { buffer: 0, byteOffset: 36, byteLength: 6 }],
    accessors: [
      { bufferView: 0, componentType: 5126, count: 3, type: "VEC3" },
      { bufferView: 1, componentType: 5123, count: 3, type: "SCALAR" },
    ],
    meshes: [{ name: "Deneme", primitives: [{ attributes: { POSITION: 0 }, indices: 1 }] }],
  };
  change(root);
  let json = JSON.stringify(root);
  json += " ".repeat((4 - new TextEncoder().encode(json).length % 4) % 4);
  const encoded = new TextEncoder().encode(json);
  const bytes = new ArrayBuffer(28 + encoded.length + 44);
  const view = new DataView(bytes);
  const set = (offset, x) => view.setUint32(offset, x, true);
  set(0, 0x46546c67); set(4, 2); set(8, bytes.byteLength);
  set(12, encoded.length); set(16, 0x4e4f534a);
  new Uint8Array(bytes, 20, encoded.length).set(encoded);
  set(20 + encoded.length, 44);
  set(24 + encoded.length, 0x004e4942);
  const start = 28 + encoded.length;
  [0, 0, 0, 1, 0, 0, 0, 1, 1].forEach((value, i) => view.setFloat32(start + 4 * i, value, true));
  [0, 1, 2].forEach((value, i) => view.setUint16(start + 36 + i * 2, value, true));
  update(view, start);
  return bytes;
}

test("decodes a local indexed triangle and projects rotations without WebGL", () => {
  const [part] = readLocalGlb(fixture());
  assert.equal(part.label, "Parça 1: Deneme");
  assert.deepEqual(part.points, [[0, 0, 0], [1, 0, 0], [0, 1, 1]]);
  assert.equal(part.totalTriangles, 1);
  assert.match(projectLocalPart(part, 0, 0), /^M[0-9. ]+L[0-9. ]+L[0-9. ]+Z$/);
  assert.notEqual(projectLocalPart(part, 90, 25), projectLocalPart(part, 0, 0));
});

test("supports a non-indexed triangle independently of node transforms", () => {
  const [part] = readLocalGlb(fixture(root => {
    delete root.meshes[0].primitives[0].indices;
    root.nodes = [{ mesh: 0, translation: [1000, 1000, 1000] }];
  }));
  assert.deepEqual(part.points[0], [0, 0, 0]);
});

test("rejects resources, additional features and invalid binary spans", () => {
  for (const change of [
    root => { root.buffers[0].uri = "https://example.invalid/part.bin"; },
    root => { root.extensionsUsed = ["KHR_draco_mesh_compression"]; },
    root => { root.textures = [{}]; },
    root => { root.accessors[0].sparse = {}; },
    root => { root.accessors[0].count = 2000000; },
    root => { root.bufferViews[0].byteLength = 12; },
    root => { root.meshes[0].primitives[0].mode = 1; },
  ]) assert.throws(() => readLocalGlb(fixture(change)), /GLB geçersiz/);
  assert.throws(() => readLocalGlb(fixture(undefined, (view, offset) => view.setUint16(offset + 36, 3, true))), /GLB geçersiz/);
  assert.throws(() => readLocalGlb(fixture(undefined, (view, offset) => view.setFloat32(offset, NaN, true))), /GLB geçersiz/);
  assert.throws(() => readLocalGlb(fixture().slice(0, -4)), /GLB geçersiz/);
});

test("assembles nested TRS and affine matrices while preserving raw local parts", () => {
  const model = readLocalGlbModel(fixture(root => {
    root.nodes = [
      { translation:[10,0,0], rotation:[0,0,Math.SQRT1_2,Math.SQRT1_2], children:[1] },
      { mesh:0, scale:[2,1,1], translation:[3,0,0] },
      { mesh:0, matrix:[1,0,0,0, 0,1,0,0, 0,0,1,0, -2,5,0,1] },
    ];
    root.scenes = [{ nodes: [2] }, { nodes: [0,2] }];
    root.scene = 1;
  }));
  assert.deepEqual(model.parts[0].points[1], [1,0,0]);
  assert.equal(model.assembly.totalTriangles, 2);
  assert.deepEqual(model.assembly.points.map(v => v.map(Math.round)),
    [[10,3,0],[10,5,0],[9,3,1],[-2,5,0],[-1,5,0],[-2,6,1]]);
});

test("rejects cyclic graphs, repeated parents, invalid transforms and unknown nodes", () => {
  for (const nodes of [
    [{ mesh:0, children:[0] }],
    [{ children:[1,1] }, { mesh:0 }],
    [{ mesh:0, rotation:[0,0,0,0] }],
    [{ mesh:0, matrix:[1,0,0,1, 0,1,0,0, 0,0,1,0, 0,0,0,1] }],
    [{ mesh:0, children:[42] }],
  ]) {
    assert.throws(() => readLocalGlbModel(fixture(root => {
      root.nodes = nodes; root.scenes = [{nodes:[0]}];
    })), /GLB geçersiz/);
  }
  assert.equal(readLocalGlbModel(fixture()).assembly, null);
});

test("zoom changes the projection of actual model geometry without changing the model", () => {
  const part = readLocalGlb(fixture())[0];
  const farther = projectLocalPart(part, 30, 20, 0.5);
  const nearer = projectLocalPart(part, 30, 20, 2.5);
  assert.notEqual(farther, nearer);
  assert.deepEqual(part.points[1], [1, 0, 0]);
  assert.throws(() => projectLocalPart(part, 30, 20, Infinity));
  assert.throws(() => projectLocalPart(part, 30, 20, 10));
});
