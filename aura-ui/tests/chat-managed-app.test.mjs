import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { checkedManagedAppStart, managedAppStartRequest } from "../src/automation/chatManagedApp.ts";

test("the chat uses the existing pinned application route, not a command or a path", () => {
  assert.deepEqual(managedAppStartRequest("notepad", null),
    { path: "/api/runtime/managed-apps/notepad/start", body: {} });
  assert.deepEqual(managedAppStartRequest("notepad", "receipt-1").body, { approval_id: "receipt-1" });
  for (const invalid of ["../notepad", "cmd.exe", "app --argument", "a/b", "-cmd"]) {
    assert.throws(() => managedAppStartRequest(invalid, null));
  }
  assert.throws(() => managedAppStartRequest("notepad", "../../foreign-token"));
});

test("chat does not announce a start for no approval, an unexpected app or invalid state", () => {
  const running = { app_id: "notepad", state: "running", approval_id: null };
  assert.deepEqual(checkedManagedAppStart(running, "notepad", "receipt-1"), running);
  assert.throws(() => checkedManagedAppStart(running, "notepad", null));
  assert.throws(() => checkedManagedAppStart(running, "different", "receipt-1"));
  const pending = { app_id: "notepad", state: "approval_required", approval_id: "receipt-1" };
  assert.deepEqual(checkedManagedAppStart(pending, "notepad", null), pending);
  assert.throws(() => checkedManagedAppStart(pending, "notepad", "older"));
});

test("file review is attached to chat, not model history; copy is explicit and bounded to excerpts", () => {
  const render = path => readFileSync(new URL(path, import.meta.url), "utf8");
  const app = render("../src/App.tsx");
  assert.match(app, /<ChatDocumentPicker onResult=\{showDocumentFindings\}/);
  assert.match(app, /<ChatManagedApp onResult=.*setChatHistory/);
  assert.match(app, /!turn\.localOnly/);
  const output = render("../src/components/ChatDocumentExport.tsx");
  assert.match(output, /onClick=\{exportCopy\}/);
  assert.match(output, /documentResult\.findings\.map/);
  assert.match(output, /text\/plain;charset=utf-8/);
  assert.doesNotMatch(output, /fetch\(|writeFile|showSaveFilePicker|input\.files/);
});
