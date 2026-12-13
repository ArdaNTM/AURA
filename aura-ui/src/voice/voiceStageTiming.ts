/** Monotonic capture timings, kept in this tab only. No audio or text lives here. */
export interface CaptureBoundary {
  lastVoice: number;
  vadFinalized: number;
}

export interface CaptureStageTiming {
  lastVoiceToVadMs: number;
  vadToFinalAsrMs: number;
  asrFinalAt: number;
}

export interface ReviewedVoiceTiming {
  lastVoiceToVadMs: number;
  vadToFinalAsrMs: number;
  reviewWaitMs: number;
}

const MAX_STAGE_MS = 600_000;

function duration(start: number, end: number): number | null {
  const ms = end - start;
  return Number.isFinite(start) && start >= 0
    && Number.isFinite(ms) && ms >= 0 && ms <= MAX_STAGE_MS ? ms : null;
}

export function finishCapture(
  boundary: CaptureBoundary | undefined, asrFinalAt: number,
): CaptureStageTiming | undefined {
  if (!boundary) return;
  const lastVoiceToVadMs = duration(boundary.lastVoice, boundary.vadFinalized);
  const vadToFinalAsrMs = duration(boundary.vadFinalized, asrFinalAt);
  if (lastVoiceToVadMs === null || vadToFinalAsrMs === null) return;
  return { lastVoiceToVadMs, vadToFinalAsrMs, asrFinalAt };
}

export function finishReview(
  capture: CaptureStageTiming | undefined, decisionAt: number,
): ReviewedVoiceTiming | undefined {
  if (!capture) return;
  const reviewWaitMs = duration(capture.asrFinalAt, decisionAt);
  if (reviewWaitMs === null) return;
  return {
    lastVoiceToVadMs: capture.lastVoiceToVadMs,
    vadToFinalAsrMs: capture.vadToFinalAsrMs,
    reviewWaitMs,
  };
}
