import assert from "node:assert/strict";
import test from "node:test";
import { PlaybackActivityTracker, voiceVisualState } from "../src/voice/voiceVisualState.ts";

const reading = { playback: false, waiting: false, microphone: false, playbackLevel: 0.9, microphoneLevel: 0.8 };
test("stale nonzero audio levels cannot appear as active microphone or playback", () => {
  assert.deepEqual(voiceVisualState(reading), { state: "idle", level: 0 });
  assert.deepEqual(voiceVisualState({ ...reading, waiting: true }), { state: "processing", level: 0 });
  assert.deepEqual(voiceVisualState({ ...reading, microphone: true }), { state: "listening", level: 0.8 });
  assert.deepEqual(voiceVisualState({ ...reading, microphone: true, playback: true }), { state: "speaking", level: 0.9 });
  assert.deepEqual(voiceVisualState({ ...reading, playback: true, playbackLevel: Number.NaN }), { state: "speaking", level: 0 });
});
test("late playback completion cannot clear a different active source", () => {
  const meter = new PlaybackActivityTracker();
  assert.equal(meter.update({ id: 1, active: true }), true);
  assert.equal(meter.update({ id: 2, active: true }), true);
  assert.equal(meter.update({ id: 1, active: false }), true);
  assert.equal(meter.update({ id: 1, active: false }), true);
  assert.equal(meter.update({ id: 2, active: false }), false);
});
