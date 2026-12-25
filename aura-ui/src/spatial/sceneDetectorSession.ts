import { adaptSceneDetectorFrames } from "./sceneDetectorFrames.ts";

type DisposableFrame = { close: () => void };
type HandResult = ReturnType<typeof adaptSceneDetectorFrames>[number];
const minIntervalMs = 80;
const maxGapMs = 250;

/** One instance per explicitly activated scene. It never acquires the camera. */
export function createSceneDetectorSession<Frame extends DisposableFrame>(options: {
  allowed: () => boolean;
  detect: (frame: Frame, timeMs: number, signal: AbortSignal) => Promise<unknown>;
  publish: (hands: HandResult) => void;
  clock?: () => number;
}) {
  const life = new AbortController();
  let active = false;
  let inFlight = false;
  let lastTime: number | null = null;
  const clock = options.clock ?? (() => performance.now());

  function start() {
    if (life.signal.aborted || !options.allowed()) return false;
    active = true;
    return true;
  }
  function stop() {
    active = false;
    life.abort();
  }
  async function submit(frame: Frame, timeMs: number): Promise<boolean> {
    if (!active || life.signal.aborted || !options.allowed() || inFlight
        || !Number.isSafeInteger(timeMs) || timeMs < 0
        || (lastTime !== null && timeMs - lastTime < minIntervalMs)) {
      frame.close();
      return false;
    }
    const gap = lastTime !== null && timeMs - lastTime > maxGapMs;
    lastTime = timeMs;
    inFlight = true;
    const mayPublish = () => active && !life.signal.aborted && options.allowed();
    let overdue = false;
    const deadline = setTimeout(() => {
      overdue = true;
      if (mayPublish()) options.publish([]);
    }, maxGapMs);
    try {
      if (gap && mayPublish()) options.publish([]);
      if (!mayPublish()) return false;
      const started = clock();
      const hands = await options.detect(frame, timeMs, life.signal);
      if (!mayPublish() || overdue) return false;
      const elapsed = clock() - started;
      if (!Number.isFinite(elapsed) || elapsed < 0 || elapsed > maxGapMs) {
        options.publish([]);
        return false;
      }
      const [parsed] = adaptSceneDetectorFrames([{ timeMs, hands }], true);
      options.publish(parsed);
      return true;
    } catch {
      if (mayPublish()) options.publish([]);
      stop();
      return false;
    } finally {
      clearTimeout(deadline);
      inFlight = false;
      frame.close();
    }
  }
  return { start, stop, submit };
}
