import type { CaptureStageTiming } from "./voiceStageTiming";

export type VoiceCaptureSource = "microphone" | "continuous" | "full-duplex";
export type VoiceHudShortcut = "status" | "capabilities" | "hud";

export interface ReviewedTranscript {
  text: string;
  source: VoiceCaptureSource;
  timing?: CaptureStageTiming;
}

export const MAX_VOICE_REVIEW_EDIT_LENGTH = 4000;

/** Validate a local correction without submitting it or changing capture timing. */
export function correctedVoiceReview(pending: ReviewedTranscript, input: string): ReviewedTranscript | null {
  const text = input.trim();
  if (!text || text.length > MAX_VOICE_REVIEW_EDIT_LENGTH) return null;
  return text === pending.text ? pending : { ...pending, text };
}

const HUD_SHORTCUTS: ReadonlyMap<string, VoiceHudShortcut> = new Map([
  ["sistem durumunu göster", "status"],
  ["yetenek merkezini aç", "capabilities"],
  ["ana ekrana dön", "hud"],
]);

/** Matches only whole Turkish phrases, after optional leading wake word and punctuation. */
export function voiceHudShortcut(transcript: string): VoiceHudShortcut | null {
  const cleaned = transcript.normalize("NFC").toLocaleLowerCase("tr-TR").trim()
    .replace(/^aura(?:\s*[,.:;!?-]\s*|\s+)/u, "")
    .replace(/[.!?…]+$/u, "").trim().replace(/\s+/gu, " ");
  return HUD_SHORTCUTS.get(cleaned) ?? null;
}

/** Preserve the visible review even if another listening segment finishes. */
export function stageVoiceReview(
  pending: ReviewedTranscript | null,
  transcript: string,
  source: VoiceCaptureSource,
  timing?: CaptureStageTiming,
): ReviewedTranscript | null {
  const text = transcript.trim();
  return pending ?? (text ? { text, source, ...(timing ? { timing } : {}) } : null);
}
