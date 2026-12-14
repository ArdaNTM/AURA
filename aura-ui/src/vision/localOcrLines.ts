export type OcrPreviewLine = { text: string; x: number; y: number; width: number; height: number };

/** Coordinates are evidence for display, never target coordinates for actions. */
export function parseOcrPreviewLines(value: unknown, preview: { width: number; height: number }, text: string): OcrPreviewLine[] {
  const sizeValid = Number.isSafeInteger(preview.width) && Number.isSafeInteger(preview.height)
    && preview.width >= 1 && preview.width <= 1280 && preview.height >= 1 && preview.height <= 1280;
  if (!sizeValid || !Array.isArray(value) || value.length > 256 || text.length > 32000) {
    throw new Error("Satır konumları önizlemeyle doğrulanamadı.");
  }
  const lines: OcrPreviewLine[] = [];
  let total = Math.max(0, value.length - 1);
  for (const candidate of value) {
    if (!candidate || typeof candidate !== "object" || Object.keys(candidate).sort().join(",") !== "height,text,width,x,y") {
      throw new Error("Satır konumları önizlemeyle doğrulanamadı.");
    }
    const { x, y, width, height, text: line } = candidate as OcrPreviewLine;
    if (typeof line !== "string" || !line || line !== line.trim() || /[\p{C}\u2028\u2029]/u.test(line)
        || ![x, y, width, height].every(Number.isSafeInteger) || x < 0 || y < 0 || width < 1 || height < 1
        || x + width > preview.width || y + height > preview.height) {
      throw new Error("Satır konumları önizlemeyle doğrulanamadı.");
    }
    total += line.length;
    if (total > 32000) throw new Error("Satır metni önizleme sınırını aştı.");
    lines.push({ text: line, x, y, width, height });
  }
  if (lines.map(line => line.text).join("\n") !== text) throw new Error("Satır metni önizlemeyle eşleşmedi.");
  return lines;
}
