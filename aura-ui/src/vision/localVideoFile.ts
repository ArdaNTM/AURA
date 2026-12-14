const VIDEO_MAX_BYTES = 128 * 1024 * 1024;

export async function acceptLocalVideoFile(file: File) {
  if (file.size < 12 || file.size > VIDEO_MAX_BYTES) return false;
  const b = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const mp4 = b[4] === 0x66 && b[5] === 0x74 && b[6] === 0x79 && b[7] === 0x70;
  const webm = b[0] === 0x1a && b[1] === 0x45 && b[2] === 0xdf && b[3] === 0xa3;
  return (mp4 && (file.type === "video/mp4" || file.type === ""))
    || (webm && (file.type === "video/webm" || file.type === ""));
}


// Retain the actual decoded timestamp and exported size, but never the source filename.
export function localFrameDownloadName(second: number, width: number, height: number): string {
  const ms = Math.round(second * 1000);
  const time = String(Math.floor(ms / 1000)).padStart(4, "0") + "-" + String(ms % 1000).padStart(3, "0");
  return `aura-video-karesi-${time}sn-${width}x${height}.png`;
}


// Accept Turkish decimal commas and playback timestamps without rounding or locale guessing.
export function parseLocalFrameTime(text: string): number | undefined {
  const clean = text.trim();
  const clock = /^([0-9]{1,2}):([0-5][0-9])(?:[.,]([0-9]{1,3}))?$/.exec(clean);
  if (clock) {
    return Number(clock[1]) * 60 + Number(clock[2]) + Number((clock[3] ?? "").padEnd(3, "0")) / 1000;
  }
  if (!/^[0-9]{1,4}(?:[.,][0-9]{1,3})?$/.test(clean)) return undefined;
  return Number(clean.replace(",", "."));
}


// Seek on the shared millisecond input grid; the exact duration is not seekable.
export function stepLocalFrameTime(second: number, duration: number, direction: -1 | 1): number | undefined {
  if (!Number.isFinite(second) || !Number.isFinite(duration) || second < 0 || second >= duration) return undefined;
  const last = Math.ceil(duration * 1000) - 1;
  const current = Math.round(second * 1000);
  const target = Math.max(0, Math.min(last, current + direction * 250));
  return target === current || (direction > 0 && target / 1000 <= second)
    || (direction < 0 && target / 1000 >= second) ? undefined : target / 1000;
}
