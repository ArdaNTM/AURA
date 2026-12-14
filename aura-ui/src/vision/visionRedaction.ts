export type PixelRect = { x: number; y: number; width: number; height: number };
export const MAX_VISION_REDACTIONS = 8;

export function intersectPixels(a: PixelRect, b: PixelRect): PixelRect | null {
  const x = Math.max(a.x, b.x), y = Math.max(a.y, b.y);
  const width = Math.min(a.x + a.width, b.x + b.width) - x;
  const height = Math.min(a.y + a.height, b.y + b.height) - y;
  return width > 0 && height > 0 ? { x, y, width, height } : null;
}

function exactRectangle(r: PixelRect): boolean {
  return [r.x, r.y, r.width, r.height, r.x + r.width, r.y + r.height].every(Number.isSafeInteger)
    && r.x >= 0 && r.y >= 0 && r.width >= 1 && r.height >= 1;
}

// Markings are expressed in the decoded source pixel grid. Only the matching
// crop pixels are overwritten, before any output scaling/resampling or encoding.
export function cropMasks(source: PixelRect, crop: PixelRect, masks: readonly PixelRect[]): PixelRect[] {
  if (!exactRectangle(source) || !exactRectangle(crop) || masks.length > MAX_VISION_REDACTIONS)
    throw new Error("Gizleme seçimi geçersiz; görsel hazırlanmadı.");
  const output: PixelRect[] = [];
  for (const mask of masks) {
    if (!exactRectangle(mask) || mask.x < source.x || mask.y < source.y
      || mask.x + mask.width > source.x + source.width || mask.y + mask.height > source.y + source.height)
      throw new Error("Gizleme alanı kaynak görselin dışında; görsel hazırlanmadı.");
    const hit = intersectPixels(mask, crop);
    if (hit) output.push({ ...hit, x: hit.x - crop.x, y: hit.y - crop.y });
  }
  return output;
}
