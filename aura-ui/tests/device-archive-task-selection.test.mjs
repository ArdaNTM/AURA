import test from "node:test";
import assert from "node:assert/strict";
import { archiveTaskTitles } from "../src/devices/archiveTaskSelection.ts";

const row = (title, completed = false) => ({ title, completed });
const rows = [row("İzmir notları"), row("Bitmiş görev", true), row("Iğdır planı"),
  row("Farklı iş"), row("aura-web-" + "A".repeat(43)), row("Alt\nsatır")];

test("archive copy preserves file order and includes only selected open task titles", () => {
  assert.deepEqual(archiveTaskTitles(rows, [2, 0], ""), ["İzmir notları", "Iğdır planı"]);
  for (const bad of [[0], [1, 2], [0, 0], [0, 4], [2, 5], [0, 7], [0, -1], [1.5, 2]]) {
    assert.equal(archiveTaskTitles(rows, bad, ""), null);
  }
});

test("archive copy refuses repeated titles, excess selection and the selected credential", () => {
  assert.equal(archiveTaskTitles([row("A"), row("A")], [0, 1], ""), null);
  const many = Array.from({ length: 13 }, (_, i) => row("Görev " + i));
  assert.equal(archiveTaskTitles(many, many.map((_, i) => i), ""), null);
  assert.equal(archiveTaskTitles(rows, [0, 3], "Farklı"), null);
});
