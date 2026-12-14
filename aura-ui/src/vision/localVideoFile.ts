const VIDEO_MAX_BYTES = 128 * 1024 * 1024;

export async function acceptLocalVideoFile(file: File) {
  if (file.size < 12 || file.size > VIDEO_MAX_BYTES) return false;
  const b = new Uint8Array(await file.slice(0, 12).arrayBuffer());
  const mp4 = b[4] === 0x66 && b[5] === 0x74 && b[6] === 0x79 && b[7] === 0x70;
  const webm = b[0] === 0x1a && b[1] === 0x45 && b[2] === 0xdf && b[3] === 0xa3;
  return (mp4 && (file.type === "video/mp4" || file.type === ""))
    || (webm && (file.type === "video/webm" || file.type === ""));
}
