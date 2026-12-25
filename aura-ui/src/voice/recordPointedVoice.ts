const MAX_BYTES = 1_048_576;
const MAX_TIME = 4000;

export async function recordPointedVoice(signal: AbortSignal): Promise<Blob> {
  signal.throwIfAborted();
  const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1 }, video: false });
  try {
    signal.throwIfAborted();
    if (stream.getTracks().length !== 1 || stream.getAudioTracks().length !== 1) throw new Error("Tek mikrofon akışı gerekli.");
    const type = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg"]
      .find(candidate => MediaRecorder.isTypeSupported(candidate));
    if (!type) throw new Error("Yerel kayıt biçimi yok.");
    const recorder = new MediaRecorder(stream, { mimeType: type });
    return await new Promise<Blob>((resolve, reject) => {
      const parts: Blob[] = [];
      let size = 0, timer: ReturnType<typeof setTimeout>;
      const cleanup = () => {
        clearTimeout(timer);
        signal.removeEventListener("abort", cancel);
        recorder.ondataavailable = null;
        recorder.onstop = null;
        recorder.onerror = null;
        parts.length = 0;
      };
      const cancel = () => {
        cleanup();
        if (recorder.state !== "inactive") recorder.stop();
        reject(new Error("Ses taslağı iptal edildi."));
      };
      recorder.ondataavailable = event => {
        size += event.data.size;
        if (size > MAX_BYTES || signal.aborted) { cancel(); return; }
        if (event.data.size) parts.push(event.data);
      };
      recorder.onerror = cancel;
      recorder.onstop = () => {
        const output = !signal.aborted && size > 0 ? new Blob(parts, { type }) : null;
        cleanup();
        if (output) resolve(output);
        else reject(new Error("Ses alınamadı."));
      };
      signal.addEventListener("abort", cancel, { once: true });
      try { recorder.start(150); }
      catch (error) { cleanup(); reject(error); return; }
      timer = setTimeout(() => { if (recorder.state !== "inactive") recorder.stop(); }, MAX_TIME);
    });
  } finally { stream.getTracks().forEach(track => track.stop()); }
}
