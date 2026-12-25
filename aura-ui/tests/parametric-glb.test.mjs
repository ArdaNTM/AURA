import assert from "node:assert/strict";
import test from "node:test";
import { encodeParametricGlb } from "../src/spatial/parametricGlb.ts";
import { readLocalGlbModel } from "../src/spatial/localGlbPreview.ts";

const tetrahedron = {
  shape: "kutu", material: "mat", display_color: "#79a9e3",
  parameters_mm: { width_mm: 100, depth_mm: 200, height_mm: 300 },
  physically_validated: false, manufacturing_approved: false,
  vertices_mm: [[0, 0, 0], [100, 0, 0], [0, 200, 0], [0, 0, 300]],
  triangles: [[0, 2, 1], [0, 1, 3], [0, 3, 2], [1, 2, 3]],
};

test("self-contained GLB round trips through the existing offline viewer at metre scale", () => {
  const blob = encodeParametricGlb(tetrahedron);
  assert.equal(blob.byteLength % 4, 0);
  const model = readLocalGlbModel(blob);
  assert.equal(model.assembly.totalTriangles, 4);
  const vertexSet = new Set(model.assembly.points.map(v => v.map(x => Math.round(x * 1000)).join(",")));
  assert.deepEqual(vertexSet, new Set(["0,0,0", "100,0,0", "0,0,-200", "0,300,0"]));
  assert.deepEqual(blob, encodeParametricGlb(tetrahedron));
  const view = new DataView(blob);
  const json = JSON.parse(new TextDecoder().decode(new Uint8Array(blob, 20, view.getUint32(12, true))));
  assert.equal(json.asset.version, "2.0");
  assert.doesNotMatch(JSON.stringify(json), /"uri"|"images"|"textures"/);
  assert.equal(json.meshes[0].extras.manufacturing_approved, false);
});

test("export rejects invalid dimensions, topology or authority flags", () => {
  assert.throws(() => encodeParametricGlb({ ...tetrahedron, manufacturing_approved: true }));
  assert.throws(() => encodeParametricGlb({ ...tetrahedron, triangles: [[0, 1, 4], ...tetrahedron.triangles] }));
  assert.throws(() => encodeParametricGlb({ ...tetrahedron, vertices_mm: [[Infinity, 0, 0], ...tetrahedron.vertices_mm] }));
});
