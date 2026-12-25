import test from "node:test";
import assert from "node:assert/strict";
import { createOfflineSceneHandSession, parseOfflineSceneHands } from "../src/spatial/offlineSceneHandSession.ts";

const hand = (confidence = .92) => ({ confidence, points: Array.from({length: 21}, (_, i) => [i / 25, .6]) });
const message = (...hands) => ({ schema: "aura.offline-hand-observations.v1", hands });
const frame = () => ({closed:0, close() {this.closed++;}});

test("only complete, bounded and high-confidence model observations are accepted", () => {
  assert.equal(parseOfflineSceneHands(message(hand(),hand())).length,2);
  assert.deepEqual(parseOfflineSceneHands(message(hand(.79))),[]);
  assert.deepEqual(parseOfflineSceneHands(message(hand(), hand(), hand())),[]);
  assert.deepEqual(parseOfflineSceneHands({...message(hand()), image:"raw pixels"}),[]);
  const broken = hand();
  broken.points[0] = [NaN,.2];
  assert.deepEqual(parseOfflineSceneHands(message(broken)),[]);
  assert.deepEqual(parseOfflineSceneHands(message({ ...hand(), identity:"ignored-person" })),[]);
});

test("inference is inactive until requested, returns only scene points and resets on model loss", async () => {
  let payload = message(hand());
  const output = [];
  const session = createOfflineSceneHandSession({ allowed: () => true, clock: () => 10,
    detect: async () => payload, publish: hands => output.push(hands) });
  assert.equal(await session.submit(frame(),0),false);
  assert.equal(session.start(),true);
  assert.equal(await session.submit(frame(),0),true);
  assert.deepEqual(output[0],[{ confidence:.92,thumb:{x:.16,y:.6},index:{x:.32,y:.6} }]);
  payload = message();
  assert.equal(await session.submit(frame(),90),true);
  assert.deepEqual(output[1],[]);
});

test("slow inference is discarded and scene tracking is reset before a fresh result", async () => {
  let t = 0, delay = 251;
  const output = [];
  const session = createOfflineSceneHandSession({ allowed: () => true, clock: () => t,
    detect: async () => { t += delay; return message(hand()); }, publish: hands => output.push(hands.length) });
  session.start();
  const first = frame();
  assert.equal(await session.submit(first,0),false);
  assert.equal(first.closed,1);
  delay = 1;
  assert.equal(await session.submit(frame(),90),true);
  assert.deepEqual(output,[0,1]);
});

test("while the detector stalls, the deadline releases tracking and discards the eventual old frame", async () => {
  let complete;
  let lost;
  const reportedLoss = new Promise(resolve => { lost = resolve; });
  const result = [];
  const s = createOfflineSceneHandSession({ allowed: () => true,
    detect: async () => new Promise(resolve => { complete = resolve; }),
    publish: hands => { result.push(hands.length); if (!hands.length) lost(); } });
  assert.equal(s.start(), true);
  const old = frame();
  const submission = s.submit(old, 0);
  await reportedLoss;
  assert.deepEqual(result, [0]);
  complete(message(hand()));
  assert.equal(await submission, false);
  assert.equal(old.closed, 1);
  assert.deepEqual(result, [0]);
  s.stop();
});
