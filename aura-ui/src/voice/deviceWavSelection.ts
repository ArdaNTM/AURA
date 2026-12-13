const RATE = 16000;
export const WAV_HEADER = 44;
export const MAX_WAV = WAV_HEADER + RATE * 2 * 15;

export async function validWav(file: File) {
  if (file.size <= WAV_HEADER || file.size > MAX_WAV || (file.size - WAV_HEADER) % 2 !== 0) return false;
  const header = new DataView(await file.slice(0, WAV_HEADER).arrayBuffer());
  return header.byteLength === WAV_HEADER &&
    header.getUint32(0) === 0x52494646 && header.getUint32(4, true) === file.size - 8 &&
    header.getUint32(8) === 0x57415645 && header.getUint32(12) === 0x666d7420 &&
    header.getUint32(16, true) === 16 && header.getUint16(20, true) === 1 &&
    header.getUint16(22, true) === 1 && header.getUint32(24, true) === 16000 &&
    header.getUint32(28, true) === 32000 && header.getUint16(32, true) === 2 &&
    header.getUint16(34, true) === 16 && header.getUint32(36) === 0x64617461 &&
    header.getUint32(40, true) === file.size - WAV_HEADER;
}

/** Millisecond selection, resolved directly into sample indexes without resampling. */
export function validSelection(file: File, start: number, end: number) {
  const size = file.size - WAV_HEADER;
  const to = end * 16;
  return Number.isInteger(start) && Number.isInteger(end) && start >= 0
    && end - start >= 300 && to * 2 <= size && size / 32 - (end - start) >= 100;
}

export async function trimWav(file: File, start: number, end: number) {
  if (!validSelection(file, start, end) || !await validWav(file)) throw new Error("wav");
  const header = await file.slice(0, WAV_HEADER).arrayBuffer();
  const view = new DataView(header);
  const bytes = (end - start) * 32;
  view.setUint32(4, bytes + 36, true);
  view.setUint32(40, bytes, true);
  return new File([header, file.slice(WAV_HEADER + start * 32, WAV_HEADER + end * 32)],
    "aura-kayit-bolumu.wav", { type: "audio/wav" });
}
