export type VoiceCaptureSource = "microphone" | "continuous" | "full-duplex";
export type VoiceHudShortcut = "status" | "capabilities" | "hud";

export interface ReviewedTranscript {
  text: string;
  source: VoiceCaptureSource;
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
): ReviewedTranscript | null {
  const text = transcript.trim();
  return pending ?? (text ? { text, source } : null);
}


/** Apply explicitly reviewed text without replacing an existing typed draft. */
export function appendReviewedTranscript(draft: string, transcript: string): string | null {
  const spoken = transcript.trim();
  if (!spoken) return null;
  const separator = draft && !/\s$/u.test(draft) ? " " : "";
  const updated = draft + separator + spoken;
  return Array.from(updated).length <= 4000 ? updated : null;
}
