/** A monotonic, in-memory observation for one explicitly submitted local chat. */
export interface ModelTextTiming {
  replyId: string;
  sentAt: number;
  firstTextMs?: number;
}

export type ModelTurnOutcome = "complete" | "cancelled" | "failed";

export function beginModelTextTiming(replyId: string, sentAt: number): ModelTextTiming | undefined {
  if (!replyId || !Number.isFinite(sentAt) || sentAt < 0) return;
  return { replyId, sentAt };
}

export function observeModelText(
  timing: ModelTextTiming | undefined, replyId: string, text: string, receivedAt: number,
): ModelTextTiming | undefined {
  if (!timing || timing.replyId !== replyId || timing.firstTextMs !== undefined) return timing;
  const ms = receivedAt - timing.sentAt;
  // Do not mistake whitespace or invisible formatting for the first model text.
  if (!text.replace(/[\p{White_Space}\p{Cf}\p{Cc}]/gu, "") || !Number.isFinite(ms) || ms < 0 || ms > 600_000) {
    return timing;
  }
  return { ...timing, firstTextMs: ms };
}

export function completeModelTextTiming(
  timing: ModelTextTiming | undefined, replyId: string, outcome: ModelTurnOutcome,
): { pending?: ModelTextTiming; sampleMs?: number } {
  if (!timing || timing.replyId !== replyId) return { pending: timing };
  return outcome === "complete" && timing.firstTextMs !== undefined
    ? { sampleMs: timing.firstTextMs }
    : {};
}
