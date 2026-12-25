import type { HandFrame, HandPreview } from "./sceneHandPreview";

export type LocalRgbFrame = { width: number; height: number; rgb: ArrayBuffer; close: () => void };
const EDGE = 384;
const clamp = (n: number) => Math.min(.13, Math.max(-.13, n));
const healthyHand = (hand: HandFrame): hand is NonNullable<HandFrame> => !!hand &&
  hand.confidence >= .8 && [hand.confidence, hand.thumb.x, hand.thumb.y, hand.index.x, hand.index.y]
    .every(n => Number.isFinite(n) && n >= 0 && n <= 1);
const centerOf = (hand: NonNullable<HandFrame>) => ({
  x: (hand.thumb.x + hand.index.x) / 2, y: (hand.thumb.y + hand.index.y) / 2,
});

/** Captures only an already playing preview, without data URLs or any network. */
export function sampleGestureFrame(
  video: Pick<HTMLVideoElement, "videoWidth" | "videoHeight" | "readyState">,
  allocate = () => document.createElement("canvas"),
): LocalRgbFrame | null {
  const { videoWidth: w, videoHeight: h } = video;
  if (!Number.isInteger(w) || !Number.isInteger(h) || w < 16 || h < 16 || video.readyState < 2) return null;
  const scale = Math.min(1, EDGE / Math.max(w, h));
  const width = Math.round(w * scale), height = Math.round(h * scale);
  if (width < 16 || height < 16) return null;
  const canvas = allocate();
  canvas.width = width;
  canvas.height = height;
  try {
    const ctx = canvas.getContext("2d", { alpha: false, willReadFrequently: true });
    if (!ctx) return null;
    ctx.drawImage(video as HTMLVideoElement, 0, 0, width, height);
    const rgba = ctx.getImageData(0, 0, width, height).data;
    if (rgba.length !== width * height * 4) return null;
    const rgb = new Uint8Array(width * height * 3);
    for (let inAt = 0, outAt = 0; inAt < rgba.length; inAt += 4) {
      rgb[outAt++] = rgba[inAt];
      rgb[outAt++] = rgba[inAt + 1];
      rgb[outAt++] = rgba[inAt + 2];
    }
    rgba.fill(0);
    return { width, height, rgb: rgb.buffer,
      close: () => { if (rgb.buffer.byteLength > 0) rgb.fill(0); } };
  } finally {
    canvas.width = 0;
    canvas.height = 0;
  }
}

/** Produces only one-shot 3D deltas. A missing or ambiguous hand drops a grab. */
export function createLiveSceneGrab(publish: (change: HandPreview) => void, emitPointer = false) {
  let previous: { x: number; y: number } | null = null;
  let closeCount = 0;
  let pointerVisible = false;
  function reset() {
    const active = previous || pointerVisible;
    previous = null; closeCount = 0; pointerVisible = false;
    if (emitPointer && active) publish({ selection: null, pointing: null, yaw: 0, pitch: 0, lost: true, released: true });
  }
  function consume(hands: readonly HandFrame[]) {
    const hand = hands.length === 1 ? hands[0] : null;
    if (!healthyHand(hand)) {
      reset();
      return;
    }
    const distance = Math.hypot(hand.index.x - hand.thumb.x, hand.index.y - hand.thumb.y);
    // The local preview is not mirrored. Its coordinates use the scene's natural orientation.
    const center = centerOf(hand);
    if (distance >= .085) {
      const wasGrabbed = !!previous;
      previous = null; closeCount = 0;
      if (emitPointer) {
        pointerVisible = true;
        publish({ selection: null, pointing: hand.index, yaw: 0, pitch: 0, lost: false,
          ...(wasGrabbed ? { released: true } : {}) });
      }
      return;
    }
    if (previous) {
      const yaw = clamp((center.x - previous.x) * 3);
      const pitch = clamp((center.y - previous.y) * 3);
      if (yaw || pitch) publish({ selection: null, yaw, pitch, lost: false });
      previous = center;
    } else {
      closeCount = distance <= .055 ? closeCount + 1 : 0;
      if (closeCount >= 3) {
        previous = center;
        publish({ selection: center, ...(emitPointer ? { pointing: center } : {}), yaw: 0, pitch: 0, lost: false });
      }
    }
  }
  return { consume, reset };
}

/** One opted-in mode, calibrated against three stable two-hand observations. */
export function createLiveSceneZoom(publish: (cameraDelta: number) => void) {
  let neutral: number | null = null;
  let offset = 0;
  let stable: number[] = [];
  function reset() { neutral = null; offset = 0; stable = []; }

  function consume(hands: readonly HandFrame[]) {
    const [left, right] = hands;
    if (hands.length !== 2 || !healthyHand(left) || !healthyHand(right)) { reset(); return; }
    // Distance is symmetric: detector ordering or handedness never changes the sign.
    const a = centerOf(left), b = centerOf(right);
    const span = Math.hypot(a.x - b.x, a.y - b.y);
    if (span < .12 || span > .9) { reset(); return; }
    if (neutral === null) {
      if (stable.some(value => Math.abs(span - value) > .025)) stable = [];
      stable.push(span);
      if (stable.length === 3) {
        neutral = stable.reduce((sum, item) => sum + item, 0) / 3;
        stable = [];
      }
      return;
    }
    const ratio = span / neutral - 1;
    const goal = Math.abs(ratio) < .045 ? 0 : Math.min(1.2, Math.max(-1.2, ratio * 3));
    const step = Math.min(.18, Math.max(-.18, goal - offset));
    if (Math.abs(step) < .012) return;
    offset += step;
    publish(-step); // Camera distance decreases as the hands spread.
  }
  return { consume, reset };
}
