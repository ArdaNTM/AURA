import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { captureWindowPreview, fitWindowFrame } from "../src/vision/localWindowPreview.ts";

function fakeStream(surface, withAudio = false) {
  const calls = { videoStops: 0, audioStops: 0, samples: 0 };
  const display = { getSettings: () => ({ displaySurface: surface }), stop: () => { calls.videoStops++; } };
  const audio = { stop: () => { calls.audioStops++; } };
  const stream = { getVideoTracks: () => [display], getAudioTracks: () => withAudio ? [audio] : [],
    getTracks: () => withAudio ? [display, audio] : [display] };
  return { stream, calls };
}

test("single window, no requested audio, and tracks stop after exactly one sample", async () => {
  const { stream, calls } = fakeStream("window");
  const frame = { width: 320, height: 200 };
  const output = await captureWindowPreview(async options => {
    assert.deepEqual(options, { video: { displaySurface: "window" }, audio: false });
    return stream;
  }, new AbortController().signal, async (_source, signal) => {
    assert.equal(signal.aborted, false);
    calls.samples++;
    return frame;
  });
  assert.equal(output, frame);
  assert.deepEqual(calls, { videoStops: 1, audioStops: 0, samples: 1 });
});

test("rejects monitor, browser tab, unknown surface and unexpected audio without sampling", async () => {
  for (const [surface, withAudio] of [["monitor", false], ["browser", false], [undefined, false], ["window", true]]) {
    const { stream, calls } = fakeStream(surface, withAudio);
    await assert.rejects(captureWindowPreview(async () => stream, new AbortController().signal, async () => {
      calls.samples++;
    }), /uygulama penceresi/);
    assert.deepEqual(calls, { videoStops: 1, audioStops: Number(withAudio), samples: 0 });
  }
});

test("a late browser picker result after cancellation releases all tracks without reading pixels", async () => {
  const { stream, calls } = fakeStream("window");
  const controller = new AbortController();
  const result = captureWindowPreview(async () => { controller.abort(); return stream; },
    controller.signal, async () => { calls.samples++; });
  await assert.rejects(result, { name: "AbortError" });
  assert.deepEqual(calls, { videoStops: 1, audioStops: 0, samples: 0 });
});

test("sampling errors still release the stream and frame size is bounded", async () => {
  const { stream, calls } = fakeStream("window");
  await assert.rejects(captureWindowPreview(async () => stream, new AbortController().signal,
    async () => { throw new Error("no frame"); }), /no frame/);
  assert.equal(calls.videoStops, 1);
  assert.deepEqual(fitWindowFrame(1920, 1080), { width: 1280, height: 720 });
  assert.deepEqual(fitWindowFrame(400, 800), { width: 400, height: 800 });
  assert.throws(() => fitWindowFrame(0, 10), /boyut/);
});

test("preview UI keeps explicit opt-in capture and no direct external or file sinks", () => {
  const src = readFileSync(new URL("../src/components/LocalWindowPreview.tsx", import.meta.url), "utf8");
  assert.match(src, /\|\| !consent\) return/);
  assert.match(src, /onClick=\{\(\) => void pickWindow\(\)\}/);
  assert.doesNotMatch(src, /\bfetch\(|localStorage|download|toDataURL|getUserMedia/);
});

test("selected-window OCR encodes only the displayed bounded canvas", async () => {
  const { encodeWindowOcr } = await import("../src/vision/encodeWindowOcr.ts");
  const canvas = { width: 1280, height: 720, toDataURL(type) {
    assert.equal(type, "image/png"); return "data:image/png;base64,cG5n";
  }};
  assert.equal(encodeWindowOcr(canvas), "cG5n");
  assert.throws(() => encodeWindowOcr({ ...canvas, width: 1281 }), /boyutu/);
  assert.throws(() => encodeWindowOcr({ ...canvas, toDataURL: () => "data:," }), /PNG/);
});

test("preview analysis requires a separate click and drops any cleared result", () => {
  const src = readFileSync(new URL("../src/components/LocalWindowPreview.tsx", import.meta.url), "utf8");
  assert.match(src, /onClick=\{\(\) => void readPreview\(\)\}/);
  assert.match(src, /drawn.current !== frame/);
  assert.match(src, /reading.current === job && !job.signal.aborted/);
  assert.match(src, /window.top === window/);
});

test("monitor capture requires explicit monitor intent and never reads a window", async () => {
  const monitor = fakeStream("monitor");
  const frame = { width: 320, height: 200 };
  assert.equal(await captureWindowPreview(async options => {
    assert.equal(options.video.displaySurface, "monitor");
    return monitor.stream;
  }, new AbortController().signal, async () => { monitor.calls.samples++; return frame; }, "monitor"), frame);
  assert.deepEqual(monitor.calls, { videoStops: 1, audioStops: 0, samples: 1 });
  const window = fakeStream("window");
  await assert.rejects(captureWindowPreview(async () => window.stream, new AbortController().signal,
    async () => { window.calls.samples++; return frame; }, "monitor"), /doğrulanmış tek bir ekran/);
  assert.equal(window.calls.samples, 0);
  assert.equal(window.calls.videoStops, 1);
});
