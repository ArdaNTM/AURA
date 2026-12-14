import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

test("voice readiness and wake opt-in precede creating the remote session, and microphone capture follows", () => {
  const controller = readFileSync(new URL("../src/voice/useFullDuplexAura.ts", import.meta.url), "utf8");
  const start = controller.slice(controller.indexOf("const start ="), controller.indexOf("const suspendCapture ="));
  assert.match(start, /wakeIntent: WakeIntent = "manual"/);
  const review = start.indexOf("await getVoiceReadiness()");
  const consent = start.indexOf("captureMode(health.sherpa_onnx, wakeIntent)");
  const server = start.indexOf('postJson("/api/speech/sessions"');
  const mic = start.indexOf("getUserMedia(");
  assert.ok(review >= 0 && review < consent && consent < server && server < mic);
  assert.match(start.slice(consent, server), /if \(document\.hidden\) throw/);
  assert.match(start.slice(server, mic), /if \(document\.hidden\) throw/);
  const routes = readFileSync(new URL("../src/voice/wakeCaptureMode.ts", import.meta.url), "utf8");
  assert.match(routes, /if \(!status\.enabled \|\| !status\.available\) \{\s+throw/);
});

test("wake feedback comes from the current session's PCM reply, not the general SSE feed", () => {
  const controller = readFileSync(new URL("../src/voice/useFullDuplexAura.ts", import.meta.url), "utf8");
  assert.match(controller, /sessionIdRef.current === createdSessionId[\s\S]+!pcmAbort.signal.aborted/);
  assert.doesNotMatch(controller, /event\.event === "SpeechWakeDetected"/);
  assert.match(controller, /if \(!isCurrentPcm\(\)\) return;\s+if \(result\.wake_detected\) \{\s+setWakeDetected\(true\);/);
  assert.match(controller, /if \(!isCurrentPcm\(\)\) return;\s+const text = result\.transcript/);
});
