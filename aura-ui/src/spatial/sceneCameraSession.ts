export type CameraPreviewState = "off" | "requesting" | "live" | "unavailable";

export type CameraFacingPreference = "auto" | "environment" | "user";
export type CameraIssue = "denied" | "missing" | "busy" | "settings" | "buffer" | "ended" | "unknown";

export function cameraIssueFromError(error: unknown): CameraIssue {
  const name = typeof error === "object" && error !== null && "name" in error ? error.name : undefined;
  if (name === "NotAllowedError" || name === "PermissionDeniedError" || name === "SecurityError") return "denied";
  if (name === "NotFoundError" || name === "DevicesNotFoundError") return "missing";
  if (name === "NotReadableError" || name === "TrackStartError" || name === "AbortError") return "busy";
  if (name === "OverconstrainedError" || name === "ConstraintNotSatisfiedError") return "settings";
  return "unknown";
}

export function cameraIssueMessage(issue: CameraIssue): string {
  switch (issue) {
    case "denied": return "Kamera izni verilmedi. Tarayıcının site ayarlarından kameraya izin verip yeniden dene.";
    case "missing": return "Kamera bulunamadı. Cihazın kamerasını veya takılı kamerayı kontrol et.";
    case "busy": return "Kamera kullanılamıyor. Kamerayı kullanan diğer uygulamaları kapatıp yeniden dene.";
    case "settings": return "Kamera bu ayarlarla açılamadı. Kamera tercihini Otomatik yapıp yeniden dene.";
    case "buffer": return "Kamera görüntüsü oynatılamadı. Kamerayı yeniden açmayı dene.";
    case "ended": return "Kamera bağlantısı sona erdi. İstersen kamerayı yeniden aç.";
    default: return "Kamera açılamadı. İzni ve cihazı kontrol edip yeniden dene.";
  }
}

export function allowLocalSceneCamera(origin: string, topLevel: boolean, secure: boolean) {
  if (!topLevel || !secure) return false;
  try {
    const url = new URL(origin);
    return (url.protocol === "https:" || url.protocol === "http:")
      && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  } catch { return false; }
}

export function createSceneCameraSession(options: {
  allowed: () => boolean;
  request: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
  publish: (state: CameraPreviewState, stream: MediaStream | null, issue?: CameraIssue) => void;
}) {
  let token = 0, pending = false;
  let live: MediaStream | null = null;
  let track: MediaStreamTrack | null = null;

  function stop(state: CameraPreviewState = "off", issue?: CameraIssue) {
    token++;
    pending = false;
    track?.removeEventListener("ended", ended);
    live?.getTracks().forEach(item => item.stop());
    live = null;
    track = null;
    options.publish(state, null, issue);
  }

  function ended() { stop("off", "ended"); }

  async function start(facing: CameraFacingPreference = "auto") {
    if (pending || live || !options.allowed()) return;
    const generation = ++token;
    pending = true;
    options.publish("requesting", null);
    try {
      const video: MediaTrackConstraints = { width: { ideal: 640 }, height: { ideal: 480 },
        frameRate: { ideal: 15, max: 20 } };
      if (facing === "environment" || facing === "user") video.facingMode = { ideal: facing };
      const stream = await options.request({ video, audio: false });
      const tracks = stream.getTracks();
      if (token !== generation || !options.allowed() || tracks.length !== 1
          || tracks[0].kind !== "video" || tracks[0].readyState !== "live") {
        tracks.forEach(item => item.stop());
        if (token === generation) stop(options.allowed() ? "unavailable" : "off");
        return;
      }
      pending = false;
      live = stream;
      track = tracks[0];
      track.addEventListener("ended", ended);
      options.publish("live", stream);
    } catch (error) {
      if (token !== generation) return;
      if (options.allowed()) stop("unavailable", cameraIssueFromError(error));
      else stop();
    }
  }

  return { start, stop };
}
