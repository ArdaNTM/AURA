import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { VoicePlaybackGate } from "../src/voice/voicePlaybackGate.ts";

test("only one audio event per explicit request and active session is playable", () => {
  const gate = new VoicePlaybackGate();
  gate.allow("current", "utterance");
  assert.equal(gate.take("current", "foreign", "utterance"), false);
  assert.equal(gate.take("different", "current", "utterance"), false);
  assert.equal(gate.take(null, "current", "utterance"), false);
  assert.equal(gate.take("current", "current", "utterance"), true);
  assert.equal(gate.take("current", "current", "utterance"), false);
});
test("interrupt rejects late audio without preventing the next explicitly requested reply", () => {
  const gate = new VoicePlaybackGate();
  gate.allow("session", "cancelled");
  gate.clear();
  gate.allow("session", "next");
  assert.equal(gate.take("session", "session", "cancelled"), false);
  assert.equal(gate.take("session", "session", "next"), true);
});
test("manual handoff stops the current sound before opening the microphone", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  assert.match(app, /dispatchEvent\(new Event\("aura:voice-barge-in"\)\);\s*voice.start\(\);[\s\S]{0,80}Sesi durdur ve konuş/);
});
