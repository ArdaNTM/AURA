import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import {
  beginModelTextTiming, observeModelText, completeModelTextTiming,
} from "../src/voice/modelTextTiming.ts";

test("records first meaningful local model text once, from explicit send", () => {
  const started = beginModelTextTiming("first", 120);
  assert.equal(observeModelText(started, "first", " \n\t\u200b", 170), started);
  assert.equal(observeModelText(started, "first", "Merhaba", 101), started);
  const observed = observeModelText(started, "first", "Merhaba", 300);
  assert.equal(observed.firstTextMs, 180);
  assert.equal(observeModelText(observed, "first", "Dünya", 410), observed);
  assert.deepEqual(completeModelTextTiming(observed, "first", "complete"), { sampleMs: 180 });
});

test("incomplete, stale, canceled and failed replies cannot publish a sample", () => {
  assert.equal(beginModelTextTiming("first", NaN), undefined);
  const started = beginModelTextTiming("next", 120);
  assert.equal(observeModelText(started, "old", "Merhaba", 300), started);
  assert.equal(observeModelText(started, "next", "Merhaba", Infinity), started);
  assert.equal(observeModelText(started, "next", "Merhaba", 600_121), started);
  assert.deepEqual(completeModelTextTiming(started, "next", "complete"), {});
  const observed = observeModelText(started, "next", "Merhaba", 300);
  assert.deepEqual(completeModelTextTiming(observed, "old", "complete"), { pending: observed });
  assert.deepEqual(completeModelTextTiming(observed, "next", "cancelled"), {});
  assert.deepEqual(completeModelTextTiming(observed, "next", "failed"), {});
});

test("the normal submitted chat is the only measured route and review does not send", () => {
  const app = readFileSync(new URL("../src/App.tsx", import.meta.url), "utf8");
  const chat = app.slice(app.indexOf('if (generated.resource_scope === "local-assistant"'), app.indexOf("const visualizationStep"));
  assert.match(chat, /beginModelTextTiming\(replyId, explicitlySentAt\)/);
  assert.equal([...app.matchAll(/= beginModelTextTiming\(/g)].length, 1);
  const submit = app.slice(app.indexOf("function handleSubmit"), app.indexOf("const coreStatus"));
  assert.match(submit, /submitExplicitCommand\(command, performance.now\(\)\)/);
  assert.match(submit, /function submitExplicitCommand\(input: string, explicitlySentAt: number\)[\s\S]*executeDirective\(text, explicitlySentAt\)/);
  const review = app.slice(app.indexOf("function insertVoiceReview"), app.indexOf("function inspectPart"));
  assert.doesNotMatch(review, /beginModelTextTiming\(|handleSubmit\(|executeDirective\(/);
  const bridge = readFileSync(new URL("../src/AuraJarvisBridge.tsx", import.meta.url), "utf8");
  assert.match(bridge, /if \(result.degraded\) \{[\s\S]*?return;[\s\S]*?onDelta\?\.\(result.assistant_reply, replyId\)/);
  assert.match(bridge, /settle\(cancelled \? "cancelled" : completed \? "complete" : "failed"\)/);
});
