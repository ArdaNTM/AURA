import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { OrderedAudioPlayback } from "../src/voice/orderedAudioPlayback.ts";
import { browserOutputDelay, speechEventMatchesSession } from "../src/voice/voiceOutputMeasurement.ts";

test("the proxy uses only valid monotonic intervals and the exact active session", () => {
  assert.equal(browserOutputDelay(50, 285), 235);
  for (const [received, signal] of [[-1, 0], [100, 50], [0, Infinity], [0, 600001], [NaN, 1]]) {
    assert.equal(browserOutputDelay(received, signal), null);
  }
  assert.equal(speechEventMatchesSession("current", "current"), true);
  for (const value of ["old", 123, null, undefined]) {
    assert.equal(speechEventMatchesSession("current", value), false);
  }
  assert.equal(speechEventMatchesSession(null, null), false);
});

test("foreground playback binds the current session, awaits WAV completion and ignores SSE audio", () => {
  const view = readFileSync(new URL("../src/voice/useFullDuplexAura.ts", import.meta.url), "utf8");
  assert.match(view, /const id = sessionId;\s+if \(!id \|\| id !== sessionIdRef.current/);
  assert.match(view, /directPlaybackRef.current\?\.abort\(\)/);
  assert.match(view, /return_audio: true,[\s\S]+controller.signal/);
  assert.match(view, /if \(!isCurrent\(\)\) return false;[\s\S]+await playback.enqueue/);
  assert.match(view, /stage: "tts_browser_first_signal"/);
  assert.doesNotMatch(view, /event.event === "SpeechAudio(?:Ready|Stop)"/);
  assert.match(view, /sessionIdRef.current = null;[\s\S]+stopPlayer\(\);[\s\S]+await captureContext/);
});

function clockedAudioFixture(t) {
  const frames = new Map();
  let amplitude = 0;
  let queued = 0;
  let audio;
  class FixtureAudioContext {
    state = "running";
    destination = {};
    async decodeAudioData(data) { return data; }
    createBufferSource() {
      audio = {
        playbackRate: {}, connect() {}, disconnect() {},
        start() {}, stop() { this.onended?.(); },
      };
      return audio;
    }
    createAnalyser() {
      return {
        frequencyBinCount: 128, connect() {}, disconnect() {},
        getByteFrequencyData(buffer) { buffer.fill(0); },
        getFloatTimeDomainData(buffer) { buffer.fill(amplitude); },
      };
    }
  }
  const old = Object.fromEntries(["window", "AudioContext", "requestAnimationFrame", "cancelAnimationFrame"].map(key => [key, globalThis[key]]));
  Object.assign(globalThis, {
    window: new EventTarget(),
    AudioContext: FixtureAudioContext,
    requestAnimationFrame(fn) { frames.set(++queued, fn); return queued; },
    cancelAnimationFrame(id) { frames.delete(id); },
  });
  t.after(() => {
    for (const [key, value] of Object.entries(old)) {
      if (value === undefined) delete globalThis[key];
      else globalThis[key] = value;
    }
  });
  return {
    advance(rms) {
      amplitude = rms;
      const callbacks = [...frames.values()];
      frames.clear();
      callbacks.forEach(callback => callback());
    },
    finish() { audio.onended?.(); },
  };
}

test("actual queued player ignores leading silence, detects signal once, and drops cancelled samples", async t => {
  const audio = clockedAudioFixture(t);
  const playback = new OrderedAudioPlayback();
  let signals = 0;
  let ready;
  const started = new Promise(resolve => { ready = resolve; });
  const first = playback.enqueue(new Blob(["fixture"]), ready, 1, () => { signals += 1; });
  await started;
  audio.advance(0.001);
  assert.equal(signals, 0);
  audio.advance(0.015);
  audio.advance(0.03);
  assert.equal(signals, 1);
  audio.finish();
  await first;

  let readyAgain;
  const startedAgain = new Promise(resolve => { readyAgain = resolve; });
  const second = playback.enqueue(new Blob(["fixture"]), readyAgain, 1, () => { signals += 1; });
  // Initial frame stays silent for the second source.
  audio.advance(0);
  await startedAgain;
  playback.cancel();
  audio.advance(0.4);
  await second;
  assert.equal(signals, 1);
});
