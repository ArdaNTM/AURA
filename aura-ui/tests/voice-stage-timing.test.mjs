import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { finishCapture, finishReview } from "../src/voice/voiceStageTiming.ts";
import { stageVoiceReview } from "../src/voice/reviewTranscript.ts";

const boundary = { lastVoice: 150, vadFinalized: 1001 };
const capture = finishCapture(boundary, 1410);

test("silence confirmation, final ASR and human review latency are separate", () => {
  assert.deepEqual(capture, { lastVoiceToVadMs: 851, vadToFinalAsrMs: 409, asrFinalAt: 1410 });
  assert.deepEqual(finishReview(capture, 4100), {
    lastVoiceToVadMs: 851, vadToFinalAsrMs: 409, reviewWaitMs: 2690,
  });
});

test("incomplete, stale, reversed or unbounded measurements cannot become results", () => {
  assert.equal(finishCapture(undefined, 1400), undefined);
  assert.equal(finishCapture(boundary, 990), undefined);
  assert.equal(finishCapture({ lastVoice: 2000, vadFinalized: 1001 }, 1400), undefined);
  assert.equal(finishCapture(boundary, Infinity), undefined);
  assert.equal(finishReview(undefined, 4200), undefined);
  assert.equal(finishReview(capture, 1300), undefined);
  assert.equal(finishReview(capture, 701_410), undefined);
});

test("a later recognition cannot relabel a transcript already awaiting explicit review", () => {
  const first = stageVoiceReview(null, "Önceki", "full-duplex", capture);
  const later = finishCapture(boundary, 1920);
  assert.equal(stageVoiceReview(first, "Sonraki", "full-duplex", later), first);
  assert.equal(stageVoiceReview(null, " ", "full-duplex", later), null);
  assert.equal(stageVoiceReview(null, "Normal mikrofon", "microphone").timing, undefined);
});

test("live capture hands timings to review only after successful current-session result", () => {
  const hook = readFileSync(new URL("../src/voice/useFullDuplexAura.ts", import.meta.url), "utf8");
  assert.match(hook, /if \(!result \|\| sessionIdRef.current !== id\) return;\s+const value = result.transcript.trim\(\)/);
  assert.match(hook, /if \(endingId !== sessionIdRef.current\) return;\s+const text = result.transcript.trim\(\)/);
  assert.match(hook, /recorderBoundariesRef.current.set\(recorder, boundary\);\s+recorder.stop/);
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  assert.match(app, /function discardVoiceReview\(\) \{\s+setVoiceReview\(null\);\s+setLastVoiceTiming\(undefined\)/);
  assert.match(app, /!voiceReview && lastVoiceTiming/);
  assert.doesNotMatch(app.slice(app.indexOf("function insertVoiceReview"), app.indexOf("function inspectPart")), /respondAsAssistant|fetch\(|executeDirective|submit\(/);
});
