import { MAX_LOCAL_OCR_IMAGE_PIXELS, MAX_LOCAL_OCR_IMAGE_SIDE } from "./localOcrImage.ts";

const MAX_PAGES = 24;
const MAX_PAGE_POINTS = 14400;

export function pdfOcrPageCount(count: number) {
  if (!Number.isSafeInteger(count) || count < 1 || count > MAX_PAGES) {
    throw new Error("OCR için 1 ile 24 sayfa arasında bir PDF seç.");
  }
  return count;
}

export function pdfOcrScale(width: number, height: number) {
  if (![width, height].every(x => Number.isFinite(x) && x >= 1 && x <= MAX_PAGE_POINTS)) {
    throw new Error("PDF sayfa ölçüsü desteklenmiyor.");
  }
  return Math.min(2, (MAX_LOCAL_OCR_IMAGE_SIDE - 1) / Math.max(width, height),
    Math.sqrt(MAX_LOCAL_OCR_IMAGE_PIXELS / ((width + 1) * (height + 1))));
}

export function pdfOcrRasterSize(width: number, height: number) {
  const w = Math.ceil(width);
  const h = Math.ceil(height);
  if (!Number.isSafeInteger(w) || !Number.isSafeInteger(h) || w < 1 || h < 1
      || w > MAX_LOCAL_OCR_IMAGE_SIDE || h > MAX_LOCAL_OCR_IMAGE_SIDE || w * h > MAX_LOCAL_OCR_IMAGE_PIXELS) {
    throw new Error("PDF sayfasının önizlemesi boyut sınırını aştı.");
  }
  return { width: w, height: h };
}
