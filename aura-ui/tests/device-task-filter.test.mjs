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
test("local task order uses Turkish letters and natural numeric ordering", async () => {
  const { orderDeviceTasks } = await import("../src/deviceTaskFilter.ts");
  const input = Object.freeze([
    { title: "İş 10" }, { title: "İş 2" }, { title: "Işık" }, { title: "Cuma" }, { title: "Çarşamba" },
  ]);
  assert.deepEqual(orderDeviceTasks(input, "title-asc").map(x => x.title), ["Cuma", "Çarşamba", "Işık", "İş 2", "İş 10"]);
  assert.deepEqual(orderDeviceTasks(input, "title-desc").map(x => x.title), ["İş 10", "İş 2", "Işık", "Çarşamba", "Cuma"]);
  assert.deepEqual(orderDeviceTasks(input, "original"), input);
  assert.notEqual(orderDeviceTasks(input, "original"), input);
  assert.equal(input[0].title, "İş 10");
});
test("changing task order resets the local draft and keeps only filtered tasks", () => {
  const source = readFileSync(new URL("../src/DeviceChat.tsx", import.meta.url), "utf8");
  assert.match(source, /orderDeviceTasks\(filterDeviceTasks\(tasks, taskQuery, taskView\), taskOrder\)/);
  assert.match(source, /setTaskOrder\(order\); setEdit\(null\); setTaskSnapshot/);
});
