import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const source = readFileSync(new URL("../src/DeviceChat.tsx", import.meta.url), "utf8");

test("reviewed short reply requires exact visible text and a trusted separate action", () => {
  const part = source.slice(source.indexOf("function sendReviewedVoiceShort"), source.indexOf("async function submitChat"));
  assert.match(part, /!isTrusted .* !transcription.microphoneAllowed .* input.value !== transcription.review/);
  assert.match(part, /pending.current \|\| savedRequest.current \|\| composer.current\?\.value.trim\(\) \|\| selectedClips.length/);
  assert.doesNotMatch(part, /directConsent|startMicrophone|stopAndConvert|synthesize/);
  assert.match(part, /reviewed: true/);
  assert.match(part, /setDraft\(\{ text, accountDerived: true \}\)/);
  assert.match(part, /submitChat\(text, key, \[\], turn\)/);
  assert.match(source, /sendReviewedVoiceShort\(event.nativeEvent.isTrusted\)/);
  assert.match(source, /voiceContext && !direct.reviewed/);
  assert.match(source, /direct && !direct.reviewed && earlySpeech/);
});
