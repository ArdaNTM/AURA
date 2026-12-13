import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { playWithOneSpeechAhead } from "../src/voice/prefetchSpeech.ts";

function deferred() {
  let resolve, reject;
  const promise = new Promise((ok, no) => { resolve = ok; reject = no; });
  return { promise, resolve, reject };
}
const flush = () => new Promise(resolve => setImmediate(resolve));

test("current playback starts first; at most one segment can be prepared ahead in source order", async () => {
  const segments = ["Merhaba.", "İkinci bölüm.", "Son bölüm."];
  const generated = segments.map(deferred), played = segments.map(deferred);
  const started = [], playedAudio = [];
  let inFlight = 0, peak = 0;
  let index = 0;
  const run = playWithOneSpeechAhead(segments, async (text, signal) => {
    assert.equal(signal.aborted, false);
    const at = started.push(text) - 1;
    peak = Math.max(peak, ++inFlight);
    try { return await generated[at].promise; }
    finally { inFlight--; }
  }, (audio, onStarted) => {
    const at = index++;
    playedAudio.push(audio);
    onStarted();
    onStarted();
    return played[at].promise;
  }, new AbortController().signal, () => true);
  await flush();
  assert.deepEqual(started, [segments[0]]);
  generated[0].resolve("aynı-wav-1");
  await flush();
  assert.deepEqual(started, segments.slice(0, 2));
  assert.deepEqual(playedAudio, ["aynı-wav-1"]);
  generated[1].resolve("aynı-wav-2");
  await flush();
  assert.deepEqual(started, segments.slice(0, 2));
  played[0].resolve();
  await flush();
  assert.deepEqual(started, segments);
  assert.deepEqual(playedAudio, ["aynı-wav-1", "aynı-wav-2"]);
  generated[2].resolve("aynı-wav-3");
  played[1].resolve();
  await flush();
  played[2].resolve();
  await run;
  assert.equal(peak, 1);
  assert.deepEqual(playedAudio, ["aynı-wav-1", "aynı-wav-2", "aynı-wav-3"]);
});

test("cancel/mute abort prevents replay, later output and resume even if enablement returns", async () => {
  const speech = new AbortController(), second = deferred(), firstPlay = deferred();
  let enabled = true;
  const requests = [], heard = [];
  const run = playWithOneSpeechAhead(["A", "B", "C"], (text, signal) => {
    requests.push(text);
    assert.equal(signal, speech.signal);
    return text === "A" ? Promise.resolve("first WAV") : second.promise;
  }, (audio, start) => {
    heard.push(audio);
    start();
    return firstPlay.promise;
  }, speech.signal, () => enabled);
  await flush();
  enabled = false;
  speech.abort();
  enabled = true;
  firstPlay.resolve();
  second.reject(new Error("AbortError"));
  await run;
  assert.deepEqual(requests, ["A", "B"]);
  assert.deepEqual(heard, ["first WAV"]);
});

test("failed lookahead finishes the current block, never skips failed speech, never starts a third", async () => {
  const held = deferred(), requests = [], heard = [];
  let finished = false;
  const run = playWithOneSpeechAhead(["A", "B", "C"], async text => {
    requests.push(text);
    if (text === "B") throw new Error("test synthesis failure");
    return text;
  }, (audio, start) => {
    heard.push(audio);
    start();
    return held.promise;
  }, new AbortController().signal, () => true);
  const expectedFailure = assert.rejects(run, /test synthesis failure/).then(() => { finished = true; });
  await flush();
  assert.equal(finished, false);
  held.resolve();
  await expectedFailure;
  assert.deepEqual(requests, ["A", "B"]);
  assert.deepEqual(heard, ["A"]);
});

test("the public chat uses lookahead only in browser fallback, and preserves model-turn errors", () => {
  const bridge = readFileSync(new URL("../src/AuraJarvisBridge.tsx", import.meta.url), "utf8");
  assert.match(bridge, /if \(sessionActive && speakThroughSession\)[\s\S]+await speakThroughSession\(queue, speechAbort.signal\)[\s\S]+else \{[\s\S]+await playIncrementalSpeech/);
  assert.match(bridge, /speechAbort.abort\(\);\s+playback.cancel\(\);/);
  assert.match(bridge, /const mute = \(\) => stopSpeech\(\);/);
  assert.match(bridge, /settle\(cancelled \? "cancelled" : completed \? "complete" : "failed"\)/);
});
