export const DIFF_SIDE_LIMIT = 1280;
export type DiffRect = Readonly<{ x: number; y: number; width: number; height: number }>;
type RgbaImage = Readonly<{ width: number; height: number; data: Uint8ClampedArray }>;

export function validateDiffRegion(width: number, height: number, rect: DiffRect) {
  return [width, height, rect.x, rect.y, rect.width, rect.height].every(Number.isSafeInteger)
    && rect.x >= 0 && rect.y >= 0 && rect.width >= 1 && rect.height >= 1
    && rect.width <= DIFF_SIDE_LIMIT && rect.height <= DIFF_SIDE_LIMIT
    && rect.width <= width - rect.x && rect.height <= height - rect.y;
}

export function compareAlignedPixels(before: RgbaImage, after: RgbaImage, rect: DiffRect, threshold: number) {
  const { width: w, height: h } = before;
  if (after.width !== w || after.height !== h || !validateDiffRegion(w, h, rect)
      || before.data.length !== w * h * 4 || after.data.length !== w * h * 4
      || !Number.isInteger(threshold) || threshold < 1 || threshold > 255) {
    throw new Error("Hizalı, eş boyutlu görseller ve geçerli bir bölge seç.");
  }
  const total = rect.width * rect.height;
  const beforeCrop = new Uint8ClampedArray(total * 4);
  const afterCrop = new Uint8ClampedArray(total * 4);
  const heat = new Uint8ClampedArray(total * 4);
  let count = 0, peak = 0, sum = 0;
  let left = rect.width, top = rect.height, right = -1, bottom = -1;
  for (let y = 0; y < rect.height; y++) {
    for (let x = 0; x < rect.width; x++) {
      const i = ((y + rect.y) * w + x + rect.x) * 4;
      const j = (y * rect.width + x) * 4;
      let delta = 0;
      for (let c = 0; c < 3; c++) {
        const a = before.data[i + c], b = after.data[i + c];
        delta = Math.max(delta, Math.abs(a - b));
        beforeCrop[j + c] = a;
        afterCrop[j + c] = b;
      }
      beforeCrop[j + 3] = afterCrop[j + 3] = heat[j + 3] = 255;
      peak = Math.max(peak, delta);
      sum += delta;
      if (delta >= threshold) {
        count++;
        left = Math.min(left, x); top = Math.min(top, y);
        right = Math.max(right, x); bottom = Math.max(bottom, y);
        heat[j] = 255; heat[j + 1] = Math.floor(delta / 2);
      } else {
        const gray = Math.floor((afterCrop[j] + afterCrop[j + 1] + afterCrop[j + 2]) / 12);
        heat[j] = heat[j + 1] = heat[j + 2] = gray;
      }
    }
  }
  return {
    beforeCrop, afterCrop, heat, total, count, peak, mean: sum / total,
    bounds: count ? { x: rect.x + left, y: rect.y + top, width: right - left + 1, height: bottom - top + 1 } : null,
  };
}

// Build a standalone transparent layer containing only thresholded RGB changes.
export function makeChangedPixelLayer(result: ReturnType<typeof compareAlignedPixels>) {
  const layer = new Uint8ClampedArray(result.afterCrop.length);
  for (let i = 0; i < layer.length; i += 4) {
    if (result.heat[i] !== 255) continue;
    layer.set(result.afterCrop.subarray(i, i + 4), i);
  }
  return layer;
}
