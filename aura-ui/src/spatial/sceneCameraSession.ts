export type CameraPreviewState = "off" | "requesting" | "live" | "unavailable";

export function allowLocalSceneCamera(origin: string, topLevel: boolean, secure: boolean) {
  if (!topLevel || !secure) return false;
  try {
    const url = new URL(origin);
    return (url.protocol === "https:" || url.protocol === "http:")
      && ["localhost", "127.0.0.1", "[::1]"].includes(url.hostname);
  } catch { return false; }
}

// A second view cannot silently acquire a new camera while the first has it.
let activePreview: symbol | null = null;
export function claimLocalCameraPreview(): (() => void) | null {
  if (activePreview !== null) return null;
  const owner = Symbol("local-camera-preview");
  activePreview = owner;
  return () => { if (activePreview === owner) activePreview = null; };
}

export function sceneCameraVisible(node: Pick<Element, "closest"> | null, visibility: DocumentVisibilityState) {
  return visibility === "visible" && node !== null && !node.closest("[hidden], [inert]");
}

export function createSceneCameraSession(options: {
  allowed: () => boolean;
  request: (constraints: MediaStreamConstraints) => Promise<MediaStream>;
  publish: (state: CameraPreviewState, stream: MediaStream | null) => void;
  claim?: () => (() => void) | null;
}) {
  let token = 0, pending = false;
  let live: MediaStream | null = null;
  let track: MediaStreamTrack | null = null;
  let release: (() => void) | null = null;

  function stop(state: CameraPreviewState = "off") {
    token++;
    pending = false;
    track?.removeEventListener("ended", ended);
    live?.getTracks().forEach(item => item.stop());
    live = null;
    track = null;
    release?.();
    release = null;
    options.publish(state, null);
  }

  function ended() { stop(); }

  async function start() {
    if (pending || live || !options.allowed()) return;
    const requestedRelease = options.claim?.();
    if (options.claim && !requestedRelease) { options.publish("unavailable", null); return; }
    const generation = ++token;
    pending = true;
    options.publish("requesting", null);
    try {
      const stream = await options.request({ video: { width: { ideal: 640 }, height: { ideal: 480 }, frameRate: { ideal: 15, max: 20 } }, audio: false });
      const tracks = stream.getTracks();
      if (token !== generation || !options.allowed() || tracks.length !== 1
          || tracks[0].kind !== "video" || tracks[0].readyState !== "live") {
        tracks.forEach(item => item.stop());
        if (token === generation) stop(options.allowed() ? "unavailable" : "off");
        return;
      }
      pending = false;
      live = stream;
      release = requestedRelease ?? null;
      track = tracks[0];
      track.addEventListener("ended", ended);
      options.publish("live", stream);
    } catch {
      if (token === generation) stop(options.allowed() ? "unavailable" : "off");
    } finally {
      // A revoked native prompt can still resolve later. Keep its claim
      // until the browser replies and any returned tracks are released.
      if (release !== requestedRelease) requestedRelease?.();
    }
  }

  return { start, stop };
}
