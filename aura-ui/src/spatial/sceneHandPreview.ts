import { adaptSceneDetectorFrames } from "./sceneDetectorFrames.ts";
type Point = { x: number; y: number };
export type HandFrame = { confidence: number; thumb: Point; index: Point } | null;
export type HandPreview = {
  selection: Point | null; yaw: number; pitch: number; lost: boolean;
  pointing?: Point | null; released?: true;
};
const within = (value: number) => Number.isFinite(value) && value >= 0 && value <= 1;
const clamp = (value: number, limit: number) => Math.min(limit, Math.max(-limit, value));

export function reviewHandFrames(frames: readonly HandFrame[], enabled: boolean): HandPreview {
  const result: HandPreview = { selection: null, yaw: 0, pitch: 0, lost: false };
  if (!enabled) return result;
  if (frames.length > 48) throw new Error("Hareket örneği çok uzun.");
  let previous: Point | null = null, closeCount = 0, grabbed = false;
  for (const frame of frames) {
    if (!frame || frame.confidence < 0.8 || !within(frame.confidence)
        || ![frame.thumb.x, frame.thumb.y, frame.index.x, frame.index.y].every(within)) {
      previous = null;
      closeCount = 0;
      grabbed = false;
      result.lost = true;
      continue;
    }
    const distance = Math.hypot(frame.index.x - frame.thumb.x, frame.index.y - frame.thumb.y);
    const center = { x: (frame.thumb.x + frame.index.x) / 2, y: (frame.thumb.y + frame.index.y) / 2 };
    if (!grabbed) {
      closeCount = distance <= 0.055 ? closeCount + 1 : 0;
      if (closeCount >= 3) {
        grabbed = true;
        previous = center;
        result.selection = center;
      }
    } else if (distance >= 0.085) {
      grabbed = false;
      previous = null;
      closeCount = 0;
    } else if (previous) {
      result.yaw = clamp(result.yaw + clamp((center.x - previous.x) * 3, 0.18), 0.9);
      result.pitch = clamp(result.pitch + clamp((center.y - previous.y) * 3, 0.18), 0.7);
      previous = center;
    }
  }
  return result;
}

const hand = (x: number, y: number, distance = 0.03): HandFrame =>
  ({ confidence: 0.96, thumb: { x: x - distance / 2, y }, index: { x: x + distance / 2, y } });

export function sceneHandExample(lost: boolean): HandFrame[] {
  const gestures = [hand(0.5, 0.5, 0.12), hand(0.5, 0.5), hand(0.5, 0.5), hand(0.5, 0.5),
    hand(0.55, 0.53), ...(lost ? [null, hand(0.85, 0.8)] : [hand(0.61, 0.57)]),
    hand(0.61, 0.57, 0.12)];
  const fixture = gestures.map((frame, i) => ({
    timeMs: i * 50,
    hands: frame ? [{ confidence: frame.confidence, points: Array.from({ length: 21 }, (_, index) =>
      index === 4 ? frame.thumb : index === 8 ? frame.index : null) }] : [],
  }));
  return adaptSceneDetectorFrames(fixture, true).map(hands => hands[0] ?? null);
}

export type TwoHandFrame = readonly [HandFrame, HandFrame];

export function reviewTwoHandZoom(frames: readonly TwoHandFrame[], enabled: boolean) {
  let zoom = 0, lost = false, stable: number[] = [];
  let neutral: number | null = null, lastTarget = 0;
  if (!enabled) return { zoom, lost };
  if (frames.length > 48) throw new Error("Hareket örneği çok uzun.");
  for (const [first, second] of frames) {
    const valid = (value: HandFrame): value is NonNullable<HandFrame> => !!value &&
      value.confidence >= 0.8 && [value.confidence, value.thumb.x, value.thumb.y, value.index.x, value.index.y].every(within);
    if (!valid(first) || !valid(second)) {
      lost = true;
      neutral = null; stable = []; lastTarget = 0;
      continue;
    }
    const distance = Math.hypot((first.thumb.x + first.index.x - second.thumb.x - second.index.x) / 2,
      (first.thumb.y + first.index.y - second.thumb.y - second.index.y) / 2);
    if (distance < 0.12) {
      lost = true;
      neutral = null; stable = []; lastTarget = 0;
      continue;
    }
    if (neutral === null) {
      if (stable.length && Math.abs(distance - stable[0]) > 0.025) stable = [];
      stable.push(distance);
      if (stable.length === 3) neutral = stable.reduce((a, b) => a + b) / 3;
      continue;
    }
    const change = distance / neutral - 1;
    const target = Math.abs(change) < 0.035 ? 0 : clamp(change * 3, 1.2);
    const step = clamp(target - lastTarget, 0.3);
    lastTarget += step;
    zoom = clamp(zoom + step, 1.2);
  }
  return { zoom, lost };
}

export function twoHandZoomExample(lost: boolean): TwoHandFrame[] {
  const pair = (spread: number): TwoHandFrame => [hand(0.5 - spread / 2, 0.5), hand(0.5 + spread / 2, 0.5)];
  return [pair(0.3), pair(0.32), pair(0.31), pair(0.42), pair(0.46),
    ...(lost ? [[hand(0.25, 0.5), null] as const, pair(0.85)] : [pair(0.5), pair(0.5)])];
}
