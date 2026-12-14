const MAX_SIDE = 8192;
const MAX_PIXELS = 3840 * 2160;
const FRAME_TIMEOUT_MS = 4000;

export function fitWindowFrame(width: number, height: number, nativePixels = false) {
  if (!Number.isSafeInteger(width) || !Number.isSafeInteger(height)
    || width < 1 || height < 1 || width > 16384 || height > 16384
    || (nativePixels && (width > MAX_SIDE || height > MAX_SIDE || width * height > MAX_PIXELS))) {
    throw new Error("Pencere görüntüsünün boyutu doğrulanamadı.");
  }
  // Keep the captured raster native: resampling a whole window before crop
  // would blend excluded pixels across a future disclosure boundary.
  if (nativePixels) return { width, height };
  const scale = Math.min(1, 1280 / Math.max(width, height));
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) };
}

async function sampleFrame(stream: MediaStream, signal: AbortSignal, nativePixels: boolean): Promise<ImageData> {
  const video = document.createElement("video");
  video.muted = true;
  video.playsInline = true;
  try {
    await new Promise<void>((resolve, reject) => {
      const stop = (error?: unknown) => {
        window.clearTimeout(timer);
        video.removeEventListener("loadeddata", loaded);
        video.removeEventListener("error", playbackError);
        signal.removeEventListener("abort", aborted);
        if (error === undefined) resolve();
        else reject(error);
      };
      const loaded = () => stop();
      const playbackError = () => stop(new Error("Pencereden görüntü alınamadı."));
      const aborted = () => stop(signal.reason ?? new DOMException("İptal edildi", "AbortError"));
      const timer = window.setTimeout(
        () => stop(new Error("Pencere görüntüsü zamanında alınamadı.")),
        FRAME_TIMEOUT_MS,
      );
      video.addEventListener("loadeddata", loaded, { once: true });
      video.addEventListener("error", playbackError, { once: true });
      signal.addEventListener("abort", aborted, { once: true });
      if (signal.aborted) { aborted(); return; }
      video.srcObject = stream;
      void video.play().catch(playbackError);
    });
    signal.throwIfAborted();
    const size = fitWindowFrame(video.videoWidth, video.videoHeight, nativePixels);
    const canvas = document.createElement("canvas");
    canvas.width = size.width;
    canvas.height = size.height;
    try {
      const context = canvas.getContext("2d");
      if (!context) throw new Error("Yerel önizleme tuvali açılamadı.");
      context.drawImage(video, 0, 0, size.width, size.height);
      return context.getImageData(0, 0, size.width, size.height);
    } finally { canvas.width = canvas.height = 0; }
  } finally {
    video.pause();
    video.srcObject = null;
  }
}

/** Only an explicitly verified window yields one picture. Never keep a live stream. */
export async function captureWindowPreview(
  chooser: (options: DisplayMediaStreamOptions) => Promise<MediaStream>,
  signal: AbortSignal,
  sample = sampleFrame,
  nativePixels = false,
  surface: "window" | "browser" = "window",
): Promise<ImageData> {
  signal.throwIfAborted();
  const stream = await chooser({ video: { displaySurface: surface }, audio: false });
  try {
    // The chooser's window option is a hint, not a permission boundary.
    signal.throwIfAborted();
    const video = stream.getVideoTracks();
    if (video.length !== 1 || video[0].getSettings().displaySurface !== surface || stream.getAudioTracks().length) {
      throw new Error(surface === "window"
        ? "Yalnızca türü doğrulanmış tek bir uygulama penceresi seçilebilir."
        : "Yalnızca türü doğrulanmış tek bir tarayıcı sekmesi seçilebilir.");
    }
    const frame = await sample(stream, signal, nativePixels);
    signal.throwIfAborted();
    return frame;
  } finally {
    for (const track of stream.getTracks()) track.stop();
  }
}
