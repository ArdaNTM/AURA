import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { filterDeviceTasks } from "../src/deviceTaskFilter.ts";

const tasks = Object.freeze([
  Object.freeze({ id: "A", title: "İzmir ve Iğdır planı", completed: false }),
  Object.freeze({ id: "B", title: "Iğdır toplantısı", completed: true }),
  Object.freeze({ id: "C", title: "İstanbul toplantısı", completed: false }),
]);
const ids = result => result.map(x => x.id);
test("task title search combines Turkish Unicode, terms and status locally", () => {
  assert.deepEqual(ids(filterDeviceTasks(tasks, "  I\u0307ZMİR   IĞDIR ", "open")), ["A"]);
  assert.deepEqual(ids(filterDeviceTasks(tasks, "IĞDIR", "complete")), ["B"]);
  assert.deepEqual(ids(filterDeviceTasks(tasks, "IĞDIR", "all")), ["A", "B"]);
  assert.deepEqual(ids(filterDeviceTasks(tasks, "iğdır", "all")), []);
  assert.deepEqual(ids(filterDeviceTasks(tasks, "  ", "open")), ["A", "C"]);
  assert.deepEqual(ids(filterDeviceTasks(tasks, "", "all")), ["A", "B", "C"]);
});
test("filtering clears a prior bulk review; only visible tasks are offered for a new review", () => {
  const source = readFileSync(new URL("../src/DeviceChat.tsx", import.meta.url), "utf8");
  const controls = source.split('>Görevlerde ara')[1].split('visibleTasks.map')[0];
  assert.match(controls, /setTaskQuery\(event\.target\.value\); setEdit\(null\); setTaskSnapshot/);
  assert.match(controls, /setTaskView\(view\); setEdit\(null\); setTaskSnapshot/);
  assert.match(controls, /<DeviceTaskStatusGroup key=\{taskSnapshot\} tasks=\{visibleTasks\}/);
  assert.doesNotMatch(controls.split("<DeviceTaskStatusGroup")[0], /fetch\(|update\(|localStorage|sessionStorage/);
});
