/** A manually selected PNG/JPEG is decoded in memory; no URL, stream or persistent storage. */
export const MAX_LOCAL_OCR_FILE_BYTES = 8 * 1024 * 1024;
export const MAX_LOCAL_OCR_IMAGE_SIDE = 4096;
export const MAX_LOCAL_OCR_IMAGE_PIXELS = 3840 * 2160;
export const MAX_LOCAL_OCR_CROP_SIDE = 1280;
export const MAX_LOCAL_OCR_PAGES = 6;
export const MAX_LOCAL_OCR_SESSION_BYTES = 24 * 1024 * 1024;

function checkedSize(width: number, height: number, format: "PNG" | "JPEG") {
  if (!width || !height || width > MAX_LOCAL_OCR_IMAGE_SIDE || height > MAX_LOCAL_OCR_IMAGE_SIDE
      || width * height > MAX_LOCAL_OCR_IMAGE_PIXELS) {
    throw new Error(`${format} boyutu en çok 4096 piksel kenar ve 8.294.400 piksel alan olabilir.`);
  }
  return { width, height };
}

function checkFile(file: Pick<File, "size" | "type">) {
  if (!Number.isSafeInteger(file.size) || file.size < 45 || file.size > MAX_LOCAL_OCR_FILE_BYTES
      || !["", "image/png", "image/jpeg"].includes(file.type)) {
    throw new Error("Her sayfa en fazla 8 MB olan bir PNG veya JPEG olmalı.");
  }
}

export function selectLocalOcrPages(files: FileList | readonly File[]) {
  if (files.length < 1 || files.length > MAX_LOCAL_OCR_PAGES) {
    throw new Error("En fazla 6 belge sayfası seç.");
  }
  const pages = Array.from(files);
  for (const page of pages) checkFile(page);
  if (pages.reduce((total, page) => total + page.size, 0) > MAX_LOCAL_OCR_SESSION_BYTES) {
    throw new Error("Belge sayfaları toplamda en fazla 24 MB olabilir.");
  }
  return pages;
}

export function localPngSize(header: ArrayBuffer) {
  const view = new DataView(header);
  if (view.byteLength !== 33 || view.getUint32(0) !== 0x89504e47 || view.getUint32(4) !== 0x0d0a1a0a
      || view.getUint32(8) !== 13 || view.getUint32(12) !== 0x49484452) {
    throw new Error("Geçerli bir PNG dosyası seç.");
  }
  return checkedSize(view.getUint32(16), view.getUint32(20), "PNG");
}

/** Scan length-delimited metadata without parsing it. Only common 8-bit JPEG SOF0/SOF2 is accepted. */
export function localJpegSize(bytes: ArrayBuffer) {
  const view = new DataView(bytes);
  const end = view.byteLength;
  const malformed = () => new Error("Geçerli, desteklenen bir JPEG dosyası seç.");
  if (end < 4 || view.getUint16(0) !== 0xffd8) throw malformed();
  let sizes: ReturnType<typeof checkedSize> | null = null;
  let pos = 2;
  for (let count = 0; count < 4096 && pos < end; count++) {
    if (view.getUint8(pos++) !== 0xff) throw malformed();
    while (pos < end && view.getUint8(pos) === 0xff) pos++;
    if (pos >= end) throw malformed();
    const marker = view.getUint8(pos++);
    if (marker === 0x00 || marker === 0x01 || (marker >= 0xd0 && marker <= 0xd9)
        || pos + 2 > end) throw malformed();
    const length = view.getUint16(pos);
    if (length < 2 || pos + length > end) throw malformed();
    if (marker === 0xc0 || marker === 0xc2) {
      if (sizes || length < 11 || view.getUint8(pos + 2) !== 8) throw malformed();
      const components = view.getUint8(pos + 7);
      if (![1, 3, 4].includes(components) || length !== 8 + 3 * components) throw malformed();
      sizes = checkedSize(view.getUint16(pos + 5), view.getUint16(pos + 3), "JPEG");
    } else if (marker === 0xda) {
      if (!sizes || length < 6) throw malformed();
      return sizes;
    } else if ((marker >= 0xc0 && marker <= 0xcf && marker !== 0xc4) || marker === 0xdc) {
      throw malformed();
    }
    pos += length;
  }
  throw malformed();
}

export async function readLocalOcrImage(file: File, signal: AbortSignal): Promise<ImageData> {
  signal.throwIfAborted();
  checkFile(file);
  const header = await file.slice(0, 33).arrayBuffer();
  signal.throwIfAborted();
  const jpeg = header.byteLength >= 2 && new DataView(header).getUint16(0) === 0xffd8;
  const format = jpeg ? "JPEG" : "PNG";
  if (file.type && file.type !== (jpeg ? "image/jpeg" : "image/png")) {
    throw new Error("Dosya türüyle içeriği uyuşmuyor.");
  }
  const size = jpeg ? localJpegSize(await file.arrayBuffer()) : localPngSize(header);
  signal.throwIfAborted();
  // Decode the selected File itself; EXIF orientation is applied before OCR coordinates are chosen.
  const bitmap = await createImageBitmap(file, { imageOrientation: "from-image" })
    .catch(() => { throw new Error(`${format} dosyası açılamadı.`); });
  try {
    signal.throwIfAborted();
    const { width, height } = bitmap;
    if ((width !== size.width || height !== size.height)
        && (!jpeg || width !== size.height || height !== size.width)) {
      throw new Error(`${format} boyutu uyuşmuyor.`);
    }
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
