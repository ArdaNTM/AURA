import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";
import { acceptLocalVideoFile, localFrameDownloadName, parseLocalFrameTime, stepLocalFrameTime } from "../src/vision/localVideoFile.ts";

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

test("download names retain actual decoded time and size without the source filename", () => {
  assert.equal(localFrameDownloadName(0, 64, 48), "aura-video-karesi-0000-000sn-64x48.png");
  assert.equal(localFrameDownloadName(37.412, 1920, 1080), "aura-video-karesi-0037-412sn-1920x1080.png");
  assert.equal(localFrameDownloadName(59.9998, 960, 540), "aura-video-karesi-0060-000sn-960x540.png");
  const source = readFileSync(new URL("../src/components/LocalVideoFrame.tsx", import.meta.url), "utf8");
  assert.match(source, /link.download = localFrameDownloadName\(frame.second, frame.width, frame.height\)/);
  assert.match(source, /element.readyState < 2\) throw new Error/);
});

test("local frame accepts playback timestamps and Turkish decimal commas, rejects ambiguous inputs", () => {
  for (const [source, seconds] of Object.entries({
    "0": 0, "0:00": 0, "1,25": 1.25, "0:01,250": 1.25, " 01:02.03 ": 62.03,
    "19:59,999": 1199.999, "1:59": 119, "0.001": 0.001
  })) assert.equal(parseLocalFrameTime(source), seconds);
  for (const source of ["", "  ", "-1", "1e2", "0:60", "00:1", "1,0001", "1:02:03", "1,2.3"]) {
    assert.equal(parseLocalFrameTime(source), undefined);
  }
  const component = readFileSync(new URL("../src/components/LocalVideoFrame.tsx", import.meta.url), "utf8");
  assert.match(component, /requested < seconds/);
  assert.match(component, /!event.nativeEvent.isTrusted/);
  assert.match(component, /event.nativeEvent.isComposing/);
});


test("comparison pins only the explicitly reviewed PNG and revokes on reset and unmount", () => {
  const component = readFileSync(new URL("../src/components/LocalVideoFrame.tsx", import.meta.url), "utf8");
  assert.match(component, /if \(event.nativeEvent.isTrusted\) pinReference\(\)/);
  assert.match(component, /URL.createObjectURL\(frame.blob\)[\s\S]*releaseReferenceUrl\(\)/);
  assert.match(component, /function reset\(\)[\s\S]*clearReference\(\)/);
  assert.match(component, /removeEventListener\("visibilitychange", onVisibility\)[\s\S]*releaseReferenceUrl\(\)/);
  assert.match(component, /URL.revokeObjectURL\(referenceUrl.current\)/);
  assert.match(component, /<LocalVideoFrameProduct blob=\{frame\.blob\}/);
});


test("comparison exports only the two reviewed image surfaces and requires a separate trusted activation", () => {
  const component = readFileSync(new URL("../src/components/LocalVideoFrame.tsx", import.meta.url), "utf8");
  const download = component.split("function downloadComparison()")[1].split("function reset()")[0];
  assert.match(download, /left.src !== reference.url/);
  assert.match(download, /right.width !== frame.width/);
  assert.match(download, /ctx.drawImage\(left,/);
  assert.match(download, /ctx.drawImage\(right,/);
  assert.match(download, /960 \/ Math.max/);
  assert.match(download, /aura-video-kare-karsilastirmasi\.png/);
  assert.doesNotMatch(download, /fetch\(|describeLocalProductFrame|element\.|fileInput/);
  assert.match(component, /if \(event.nativeEvent.isTrusted\) downloadComparison\(\)/);
});

test("returning to the pinned time explicitly seeks that exact timestamp and keeps the reference", () => {
  const ui = readFileSync(new URL("../src/components/LocalVideoFrame.tsx", import.meta.url), "utf8");
  const action = ui.slice(ui.indexOf('disabled={busy || frame?.second === reference.second}'),
    ui.indexOf('Referans zamanını yeniden önizle'));
  assert.match(action, /nativeEvent\.isTrusted/);
  assert.match(action, /void preview\(reference\.second\)/);
  assert.doesNotMatch(action, /clearReference|pinReference|fetch/);
  assert.match(ui, /element\.currentTime = second/);
});

test("quarter-second preview steps never seek to the excluded endpoint", () => {
  assert.equal(stepLocalFrameTime(1.165, 4, 1), 1.415);
  assert.equal(stepLocalFrameTime(1.165, 4, -1), 0.915);
  assert.equal(stepLocalFrameTime(0.1, 4, -1), 0);
  assert.equal(stepLocalFrameTime(0, 4, -1), undefined);
  assert.equal(stepLocalFrameTime(3.9, 4, 1), 3.999);
  assert.equal(stepLocalFrameTime(3.999, 4, 1), undefined);
  assert.equal(stepLocalFrameTime(0, 0.0015, 1), 0.001);
  assert.equal(stepLocalFrameTime(4, 4, 1), undefined);
  assert.equal(stepLocalFrameTime(NaN, 4, 1), undefined);
});
