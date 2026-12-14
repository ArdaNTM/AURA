import type { ReviewedTranscript } from "./reviewTranscript";

export type RehearsalSource = "current" | "original";
export const MAX_REHEARSAL_CHARS = 420;

/** Only an explicit nonempty contiguous selection from this exact review snapshot. */
export function rehearsalSelection(
  review: ReviewedTranscript, source: RehearsalSource, start: number, end: number,
): string | null {
  const snapshot = source === "current" ? review.text : source === "original" ? review.originalText : undefined;
  if (!snapshot || !Number.isSafeInteger(start) || !Number.isSafeInteger(end)
      || start < 0 || end <= start || end > snapshot.length || end - start > MAX_REHEARSAL_CHARS) return null;
  const text = snapshot.slice(start, end).trim();
  if (!text || /[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u202a-\u202e\u2066-\u2069]/u.test(text)) return null;
  // A browser selection can bisect a UTF-16 surrogate pair; do not send a damaged glyph.
  if (/\p{Surrogate}/u.test(text)) return null;
  return text;
}
