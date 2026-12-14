import assert from "node:assert/strict";
import test from "node:test";
import { readFileSync } from "node:fs";
import { captureMode } from "../src/voice/wakeCaptureMode.ts";

test("explicit Hey AURA uses acoustic readiness, never falls back to general ASR", () => {
  for (const profile of [
    { enabled: false, available: false },
    { enabled: true, available: false },
    { enabled: false, available: true },
  ]) assert.throws(() => captureMode(profile, "acoustic"), /Mikrofon açılmadı/);
  assert.equal(captureMode({ enabled: true, available: true }, "acoustic"), "acoustic");
});

test("separately consented manual input stays distinct from a wake request", () => {
  assert.equal(captureMode({ enabled: false, available: false }, "manual"), "manual");
  assert.throws(() => captureMode({ enabled: true, available: true }, "manual"), /onayı ayrı/);
});

test("home wake button shares the consented PCM session; legacy ambient hook is not mounted", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const hook = readFileSync(new URL("../src/voice/useFullDuplexAura.ts", import.meta.url), "utf8");
  assert.match(app, /fullDuplex\.start\("acoustic"\)/);
  assert.doesNotMatch(app, /useContinuousAuraVoice/);
  assert.ok(hook.indexOf("captureMode(health.sherpa_onnx, wakeIntent)") < hook.indexOf("await navigator.mediaDevices.getUserMedia"));
  assert.match(hook, /pcm_base64: encoded, end: false/);
  assert.match(hook, /onTranscriptRef\.current\(text, finishCapture/);
});
