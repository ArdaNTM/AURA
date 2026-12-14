import { parseOcrPreviewLines, type OcrPreviewLine } from "./localOcrLines.ts";

const MAX_SELECTED = 32;
const MAX_NOTE_BYTES = 56_000;
const SHA256 = /^[0-9a-f]{64}$/;
export const MAX_OCR_EVIDENCE_LINES = MAX_SELECTED;

export type LocalOcrSource = {
  language: "eng" | "tur" | "eng+tur";
  sha256: string;
  width: number;
  height: number;
};

export async function verifyLocalOcrCrop(png: string, claimedDigest: unknown): Promise<string> {
  if (typeof claimedDigest !== "string" || !SHA256.test(claimedDigest) || png.length > 11_184_812) {
    throw new Error("OCR kaynağının özeti doğrulanamadı.");
  }
  const bytes = Uint8Array.from(atob(png), char => char.charCodeAt(0));
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  const actual = Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("");
  if (actual !== claimedDigest) throw new Error("OCR yanıtı bu önizlemeye ait değil.");
  return actual;
}

/** A local evidence note; positions are relative to the rendered crop, not to the screen. */
export function prepareOcrEvidenceNote(source: LocalOcrSource, lines: OcrPreviewLine[], selected: number[]): string {
  if (!SHA256.test(source.sha256) || !["eng", "tur", "eng+tur"].includes(source.language)
      || selected.length < 1 || selected.length > MAX_SELECTED || new Set(selected).size !== selected.length
      || selected.some(index => !Number.isSafeInteger(index) || index < 0 || index >= lines.length)) {
    throw new Error("Dışa aktarılacak OCR satırları doğrulanamadı.");
  }
  const ordered = [...selected].sort((a, b) => a - b);
  const picked = ordered.map(index => lines[index]);
  const readable = parseOcrPreviewLines(picked, source, picked.map(line => line.text).join("\n"));
  const body = JSON.stringify({
    schema: "aura.local_ocr_note.v1",
    source: { language: source.language, preview_png_sha256: source.sha256, preview_width_px: source.width,
      preview_height_px: source.height, coordinate_system: "preview-relative-pixels" },
    trust: "UNTRUSTED_OCR_TEXT",
    lines: readable.map((line, index) => ({ ordinal: ordered[index] + 1,
      text: line.text, box: { x: line.x, y: line.y, width: line.width, height: line.height } })),
  }, null, 2) + "\n";
  if (new TextEncoder().encode(body).length > MAX_NOTE_BYTES) throw new Error("Seçilen satırlar dosya sınırını aştı.");
  return body;
}
