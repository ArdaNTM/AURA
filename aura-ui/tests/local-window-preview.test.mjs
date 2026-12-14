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
  assert.deepEqual(fitWindowFrame(1920, 1080, true), { width: 1920, height: 1080 });
  assert.throws(() => fitWindowFrame(4096, 2160, true), /boyut/);
});

test("preview UI keeps explicit opt-in capture and no direct external or file sinks", () => {
  const src = readFileSync(new URL("../src/components/LocalWindowPreview.tsx", import.meta.url), "utf8");
  assert.match(src, /surface === "window" \? !consent : !tabConsent \|\| !canReadLocal/);
  assert.match(src, /event.nativeEvent.isTrusted\) void pickWindow\("window"\)/);
  assert.match(src, /event.nativeEvent.isTrusted\) void pickWindow\("browser"\)/);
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

test("owner OCR crop copies only exact selected rows, without adjacent pixels", async () => {
  const { copyWindowOcrRegion } = await import("../src/vision/encodeWindowOcr.ts");
  const frame = {
    width: 4, height: 3,
    data: new Uint8ClampedArray(Array.from({ length: 48 }, (_, index) => index)),
  };
  const selection = { x: 1, y: 1, width: 2, height: 2 };
  const crop = copyWindowOcrRegion(frame, selection);
  assert.deepEqual([...crop], [20, 21, 22, 23, 24, 25, 26, 27, 36, 37, 38, 39, 40, 41, 42, 43]);
  crop.fill(0);
  assert.equal(frame.data[20], 20);
  for (const invalid of [{ x: -1 }, { y: 1.2 }, { width: 0 }, { width: 4 }, { height: Infinity }]) {
    assert.throws(() => copyWindowOcrRegion(frame, { ...selection, ...invalid }), /geçerli bir bölge/);
  }
  assert.throws(() => copyWindowOcrRegion({ ...frame, width: 5 }, selection), /geçerli bir bölge/);
});

test("only the encoded preview tied to the current frame and region is sent", () => {
  const src = readFileSync(new URL("../src/components/LocalWindowPreview.tsx", import.meta.url), "utf8");
  assert.match(src, /selection\.crop\.frame !== frame \|\| selection\.crop !== approved\.current \|\| selection\.crop\.region !== region/);
  assert.match(src, /context\.putImageData\(crop\.pixels, 0, 0\)[\s\S]*png: encodeWindowOcr\(target\)/);
  assert.match(src, /image_base64: selection\.png/);
  assert.doesNotMatch(src, /encodeWindowOcr\(source\)/);
});

test("OCR locations remain pixel-bounded and tied to the exact selected text", async () => {
  const { parseOcrPreviewLines } = await import("../src/vision/localOcrLines.ts");
  const frame = { width: 40, height: 20 };
  const voice = { text: "Başlık", x: 2, y: 1, width: 33, height: 8 };
  assert.deepEqual(parseOcrPreviewLines([voice], frame, "Başlık"), [voice]);
  assert.deepEqual(parseOcrPreviewLines([], frame, ""), []);
  assert.throws(() => parseOcrPreviewLines([voice], frame, "Different text"));
  assert.throws(() => parseOcrPreviewLines([{ ...voice, x: -1 }], frame, "Başlık"));
  assert.throws(() => parseOcrPreviewLines([{ ...voice, width: 41 }], frame, "Başlık"));
  assert.throws(() => parseOcrPreviewLines([{ ...voice, y: 0.5 }], frame, "Başlık"));
  assert.throws(() => parseOcrPreviewLines([{ ...voice, text: "A\u202EB" }], frame, "A\u202EB"));
  assert.throws(() => parseOcrPreviewLines([{ ...voice, extra: true }], frame, "Başlık"));
  assert.throws(() => parseOcrPreviewLines(Array(257).fill(voice), frame, ""));
});

test("owner OCR replaces even transparent secret bytes before PNG, clipped to the approved read area", async () => {
  const { copyWindowOcrRegion } = await import("../src/vision/encodeWindowOcr.ts");
  const frame = {
    width: 4, height: 3,
    data: new Uint8ClampedArray(Array.from({ length: 48 }, (_, index) => index)),
  };
  const selection = { x: 1, y: 1, width: 2, height: 2 };
  const masks = [
    { x: 0, y: 0, width: 2, height: 2 },
    { x: 2, y: 2, width: 2, height: 1 },
    { x: 0, y: 2, width: 1, height: 1 },
  ];
  assert.deepEqual([...copyWindowOcrRegion(frame, selection, masks)],
    [0, 0, 0, 255, 24, 25, 26, 27, 36, 37, 38, 39, 0, 0, 0, 255]);
  assert.equal(frame.data[20], 20);
  assert.throws(() => copyWindowOcrRegion(frame, selection, [{ x: 3, y: 2, width: 2, height: 1 }]), /dışında/);
  assert.throws(() => copyWindowOcrRegion(frame, selection, Array(9).fill(masks[0])), /geçersiz/);
});

test("explicit browser tab choice samples only browser surfaces and releases the track", async () => {
  for (const [surface, audio, accepts] of [["browser", false, true], ["browser", true, false],
    ["window", false, false], ["monitor", false, false], [undefined, false, false]]) {
    const { stream, calls } = fakeStream(surface, audio);
    const frame = { width: 800, height: 600 };
    const operation = captureWindowPreview(async options => {
      assert.deepEqual(options, { video: { displaySurface: "browser" }, audio: false });
      return stream;
    }, new AbortController().signal, async (_source, _signal, nativePixels) => {
      assert.equal(nativePixels, true);
      calls.samples++;
      return frame;
    }, true, "browser");
    if (accepts) assert.equal(await operation, frame);
    else await assert.rejects(operation, /tarayıcı sekmesi/);
    assert.deepEqual(calls, { videoStops: 1, audioStops: Number(audio), samples: Number(accepts) });
  }
});
