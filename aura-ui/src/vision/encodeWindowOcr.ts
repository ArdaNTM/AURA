import { MAX_LOCAL_OCR_CROP_SIDE, MAX_LOCAL_OCR_IMAGE_PIXELS, MAX_LOCAL_OCR_IMAGE_SIDE } from "./localOcrImage.ts";

import { cropMasks } from "./visionRedaction.ts";

/** Encode only the already reviewed, bounded display canvas; never recapture. */
export function encodeWindowOcr(canvas: Pick<HTMLCanvasElement, "width" | "height" | "toDataURL">): string {
  const maxSide = MAX_LOCAL_OCR_CROP_SIDE;
  if (!Number.isSafeInteger(canvas.width) || !Number.isSafeInteger(canvas.height)
      || canvas.width < 1 || canvas.height < 1 || canvas.width > maxSide || canvas.height > maxSide) {
    throw new Error("Pencere karesinin boyutu geçersiz.");
  }
  const prefix = "data:image/png;base64,";
  const png = canvas.toDataURL("image/png");
  const maxEncoded = Math.ceil(8 * 1024 * 1024 / 3) * 4;
  if (!png.startsWith(prefix) || png.length <= prefix.length || png.length > maxEncoded + prefix.length) {
    throw new Error("Pencere karesi desteklenen PNG biçiminde değil.");
  }
  return png.slice(prefix.length);
}

export type WindowOcrRegion = { x: number; y: number; width: number; height: number };

/** Copy exact rows from the reviewed local frame; interpolation cannot leak outside. */
export function copyWindowOcrRegion(frame: Pick<ImageData, "data" | "width" | "height">, region: WindowOcrRegion, masks: readonly WindowOcrRegion[] = []): Uint8ClampedArray<ArrayBuffer> {
  const { x, y, width, height } = region;
  if (![frame.width, frame.height, x, y, width, height].every(Number.isSafeInteger)
      || frame.width < 1 || frame.height < 1 || frame.width > MAX_LOCAL_OCR_IMAGE_SIDE || frame.height > MAX_LOCAL_OCR_IMAGE_SIDE
      || frame.width * frame.height > MAX_LOCAL_OCR_IMAGE_PIXELS
      || frame.data.length !== frame.width * frame.height * 4
      || x < 0 || y < 0 || width < 1 || height < 1 || width > MAX_LOCAL_OCR_CROP_SIDE
      || height > MAX_LOCAL_OCR_CROP_SIDE || x + width > frame.width || y + height > frame.height) {
    throw new Error("Önizlemenin içinde geçerli bir bölge seç.");
  }
  const hidden = cropMasks({ x: 0, y: 0, width: frame.width, height: frame.height }, region, masks);
  const pixels = new Uint8ClampedArray(width * height * 4);
  for (let row = 0; row < height; row++) {
    const start = ((y + row) * frame.width + x) * 4;
    pixels.set(frame.data.subarray(start, start + width * 4), row * width * 4);
  }
  for (const mask of hidden) {
    for (let row = mask.y; row < mask.y + mask.height; row++) {
      const start = (row * width + mask.x) * 4;
      const end = start + mask.width * 4;
      pixels.fill(0, start, end);
      for (let alpha = start + 3; alpha < end; alpha += 4) pixels[alpha] = 255;
    }
  }
  return pixels;
}
