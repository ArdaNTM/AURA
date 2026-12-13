/** Encode only the already reviewed, bounded display canvas; never recapture. */
export function encodeWindowOcr(canvas: Pick<HTMLCanvasElement, "width" | "height" | "toDataURL">): string {
  const maxSide = 1280;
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
export function copyWindowOcrRegion(frame: Pick<ImageData, "data" | "width" | "height">, region: WindowOcrRegion): Uint8ClampedArray<ArrayBuffer> {
  const { x, y, width, height } = region;
  if (![frame.width, frame.height, x, y, width, height].every(Number.isSafeInteger)
      || frame.width < 1 || frame.height < 1 || frame.width > 1280 || frame.height > 1280
      || frame.data.length !== frame.width * frame.height * 4
      || x < 0 || y < 0 || width < 1 || height < 1 || x + width > frame.width || y + height > frame.height) {
    throw new Error("Önizlemenin içinde geçerli bir bölge seç.");
  }
  const pixels = new Uint8ClampedArray(width * height * 4);
  for (let row = 0; row < height; row++) {
    const start = ((y + row) * frame.width + x) * 4;
    pixels.set(frame.data.subarray(start, start + width * 4), row * width * 4);
  }
  return pixels;
}
