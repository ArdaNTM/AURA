import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const duplex = readFileSync(new URL("../src/voice/useFullDuplexAura.ts", import.meta.url), "utf8");
const panel = readFileSync(new URL("../src/FullDuplexPanel.tsx", import.meta.url), "utf8");
const mobile = readFileSync(new URL("../../apps/ipad/AURA.swiftpm/ContentView.swift", import.meta.url), "utf8");

test("wake mode is only started through opt-in and carries no command authority", () => {
  assert.match(panel, /voice.start\(true, true\)/);
  assert.match(duplex, /wake_confirmed: textWake/);
  const event = duplex.slice(duplex.indexOf("if (result.wake_detected)"), duplex.indexOf("const value = result.transcript.trim()"));
  assert.match(event, /setWakeDetected\(true\)/);
  assert.doesNotMatch(event, /onTranscriptRef|runGovernedGoal/);
});
test("wake window is bounded and closes when not visible", () => {
  assert.match(duplex, /setTimeout\(\(\) => setWakeDeadline\(true\), 45_000\)/);
  assert.match(duplex, /document.hidden && wakeTimer.current !== null/);
  assert.match(mobile, /value != \.active && wakeWindow/);
});
