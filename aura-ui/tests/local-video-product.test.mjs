import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";

test("video recognition uses separate trusted review and send, with an exact local PNG", () => {
  const component = readFileSync(new URL("../src/components/LocalVideoFrameProduct.tsx", import.meta.url), "utf8");
  const parent = readFileSync(new URL("../src/components/LocalVideoFrame.tsx", import.meta.url), "utf8");
  assert.match(parent, /<LocalVideoFrameProduct blob=\{frame\.blob\}/);
  assert.match(component, /if \(event.nativeEvent.isTrusted\) void prepare\(\)/);
  assert.match(component, /if \(event.nativeEvent.isTrusted\) void inspect\(\)/);
  assert.match(component, /img src=\{pngPrefix \+ image\}/);
  assert.match(component, /describeLocalProductFrame\(image, job.signal\)/);
  assert.match(component, /pending.current\?\.abort\(\)/);
  assert.doesNotMatch(component, /getUserMedia|getDisplayMedia|fetch\(|\.play\(/);
});
