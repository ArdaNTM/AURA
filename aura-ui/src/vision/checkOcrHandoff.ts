/** Exact local byte comparison, not a signature or verification of recognized text. */
export async function checkOcrHandoff(note: Blob, png: Blob): Promise<boolean> {
  if (!note.size || note.size > 56_000 || png.size < 33 || png.size > 8_388_608) throw new Error("Dosya boyutu desteklenmiyor.");
  const data = JSON.parse(new TextDecoder("utf-8", { fatal: true }).decode(await note.arrayBuffer()));
  const source = data?.source;
  if (data?.schema !== "aura.local_ocr_note.v1" || data.trust !== "UNTRUSTED_OCR_TEXT"
      || source?.coordinate_system !== "preview-relative-pixels"
      || typeof source.preview_png_sha256 !== "string" || !/^[a-f0-9]{64}$/.test(source.preview_png_sha256)
      || !Number.isSafeInteger(source.preview_width_px) || !Number.isSafeInteger(source.preview_height_px)
      || source.preview_width_px < 1 || source.preview_height_px < 1) throw new Error("OCR notu biçimi desteklenmiyor.");
  const bytes = new Uint8Array(await png.arrayBuffer());
  const header = [137, 80, 78, 71, 13, 10, 26, 10, 0, 0, 0, 13, 73, 72, 68, 82];
  if (!header.every((value, i) => value === bytes[i])) throw new Error("PNG başlığı geçersiz.");
  const view = new DataView(bytes.buffer);
  if (view.getUint32(16) !== source.preview_width_px || view.getUint32(20) !== source.preview_height_px) return false;
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", bytes));
  return Array.from(digest, byte => byte.toString(16).padStart(2, "0")).join("") === source.preview_png_sha256;
}
