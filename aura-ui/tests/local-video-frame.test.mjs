import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";
import { acceptLocalVideoFile } from "../src/vision/localVideoFile.ts";

test("local frame input checks size, MIME and browser video container signature", async () => {
  const mp4 = new Uint8Array([0, 0, 0, 24, 102, 116, 121, 112, 105, 115, 111, 109]);
  const webm = new Uint8Array([26, 69, 223, 163, 0, 0, 0, 0, 0, 0, 0, 0]);
  assert.equal(await acceptLocalVideoFile(new File([mp4], "clip.mp4", { type: "video/mp4" })), true);
  assert.equal(await acceptLocalVideoFile(new File([webm], "clip.webm")), true);
  assert.equal(await acceptLocalVideoFile(new File([webm], "wrong.mp4", { type: "video/mp4" })), false);
  assert.equal(await acceptLocalVideoFile(new File(["#EXTM3U\nhttps://example.test/clip.mp4"], "wrong.mp4", { type: "video/mp4" })), false);
  assert.equal(await acceptLocalVideoFile({ size: 128 * 1024 * 1024 + 1,
    slice: () => assert.fail("oversized input was read") }), false);
});

test("video extraction only uses a local object URL, explicit preview/download and visibility cleanup", () => {
  const source = readFileSync(new URL("../src/components/LocalVideoFrame.tsx", import.meta.url), "utf8");
  assert.doesNotMatch(source, /fetch\(|\.play\(|getUserMedia|getDisplayMedia|console\.(?:log|info)/);
  assert.match(source, /URL.createObjectURL\(file\)/);
  assert.match(source, /URL.revokeObjectURL\(source.url\)/);
  assert.match(source, /if \(event.nativeEvent.isTrusted\) void preview\(\)/);
  assert.match(source, /if \(!event.nativeEvent.isTrusted \|\| document.visibilityState !== "visible"\) return;/);
  assert.match(source, /document.addEventListener\("visibilitychange", onVisibility\)/);
});
