/** A manually selected PNG is decoded in memory; no URL, stream or persistent storage. */
export const MAX_LOCAL_OCR_FILE_BYTES = 8 * 1024 * 1024;
export const MAX_LOCAL_OCR_IMAGE_SIDE = 4096;
export const MAX_LOCAL_OCR_IMAGE_PIXELS = 3840 * 2160;
export const MAX_LOCAL_OCR_CROP_SIDE = 1280;

export function localPngSize(header: ArrayBuffer) {
  const view = new DataView(header);
  if (view.byteLength !== 33 || view.getUint32(0) !== 0x89504e47 || view.getUint32(4) !== 0x0d0a1a0a
      || view.getUint32(8) !== 13 || view.getUint32(12) !== 0x49484452) {
    throw new Error("Geçerli bir PNG dosyası seç.");
  }
  const width = view.getUint32(16);
  const height = view.getUint32(20);
  if (!width || !height || width > MAX_LOCAL_OCR_IMAGE_SIDE || height > MAX_LOCAL_OCR_IMAGE_SIDE
      || width * height > MAX_LOCAL_OCR_IMAGE_PIXELS) {
    throw new Error("PNG boyutu en çok 4096 piksel kenar ve 8.294.400 piksel alan olabilir.");
  }
  return { width, height };
}

export async function readLocalOcrImage(file: File, signal: AbortSignal): Promise<ImageData> {
  signal.throwIfAborted();
  if (!Number.isSafeInteger(file.size) || file.size < 45 || file.size > MAX_LOCAL_OCR_FILE_BYTES
      || (file.type !== "" && file.type !== "image/png")) {
    throw new Error("En fazla 8 MB boyutunda bir PNG dosyası seç.");
  }
  const { width, height } = localPngSize(await file.slice(0, 33).arrayBuffer());
  signal.throwIfAborted();
  // Decode the selected File itself. Its name, metadata and original bytes never enter the OCR request.
  const bitmap = await createImageBitmap(file).catch(() => { throw new Error("PNG dosyası açılamadı."); });
  try {
    signal.throwIfAborted();
    if (bitmap.width !== width || bitmap.height !== height) throw new Error("PNG boyutu uyuşmuyor.");
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    try {
      const ctx = canvas.getContext("2d", { alpha: false });
      if (!ctx) throw new Error("Yerel önizleme tuvali açılamadı.");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, width, height);
      ctx.drawImage(bitmap, 0, 0);
      return ctx.getImageData(0, 0, width, height);
    } finally { canvas.width = canvas.height = 0; }
  } finally { bitmap.close(); }
}

export function initialOcrImageRegion(width: number, height: number) {
  return { x: 0, y: 0, width: Math.min(width, MAX_LOCAL_OCR_CROP_SIDE),
    height: Math.min(height, MAX_LOCAL_OCR_CROP_SIDE) };
}
