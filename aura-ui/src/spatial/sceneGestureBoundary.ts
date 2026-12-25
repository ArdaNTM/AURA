import type { HandPreview } from "./sceneHandPreview";

const FIELDS = new Set(["selection", "pointing", "yaw", "pitch", "lost", "released"]);
const point = (raw: unknown): { x: number; y: number } | null => {
  if (!raw || typeof raw !== "object" || Object.keys(raw).length !== 2 || !("x" in raw) || !("y" in raw)
      || typeof raw.x !== "number" || typeof raw.y !== "number"
      || !Number.isFinite(raw.x) || !Number.isFinite(raw.y) || raw.x < 0 || raw.x > 1 || raw.y < 0 || raw.y > 1) return null;
  return { x: raw.x, y: raw.y };
};

/** Only this data-only presentation envelope may leave the gesture adapter. */
export function safeSceneGesture(raw: unknown): HandPreview | null {
  if (!raw || typeof raw !== "object" || Object.keys(raw).some(key => !FIELDS.has(key))
      || !("selection" in raw) || !("yaw" in raw) || !("pitch" in raw) || !("lost" in raw)
      || typeof raw.yaw !== "number" || typeof raw.pitch !== "number"
      || !Number.isFinite(raw.yaw) || !Number.isFinite(raw.pitch)
      || Math.abs(raw.yaw) > .13 || Math.abs(raw.pitch) > .13 || typeof raw.lost !== "boolean"
      || ("released" in raw && raw.released !== true)) return null;
  const selection = raw.selection === null ? null : point(raw.selection);
  if (raw.selection !== null && !selection) return null;
  const marker = "pointing" in raw && raw.pointing !== null ? point(raw.pointing) : null;
  if ("pointing" in raw && raw.pointing !== null && !marker) return null;
  if (raw.lost || "released" in raw) {
    return { selection: null, pointing: raw.lost ? null : marker, yaw: 0, pitch: 0, lost: raw.lost, released: true };
  }
  return { selection, yaw: raw.yaw, pitch: raw.pitch, lost: false, ...("pointing" in raw ? { pointing: marker } : {}) };
}

export function safeSceneZoom(raw: unknown): number | null {
  return typeof raw === "number" && Number.isFinite(raw) && Math.abs(raw) <= .18 ? raw : null;
}

export function isSceneDimensionDraft(raw: string): boolean {
  const value = raw.normalize("NFC").toLocaleLowerCase("tr").trim().replace(/\.$/, "");
  return /^(?:genişliğini|derinliğini|yüksekliğini|yarıçapını)\s+(?:[0-9]{1,3}(?:[.,][0-9]{1,3})?\s*(?:mm|cm)\s+)?(?:artır|arttır|azalt|yap)$/.test(value);
}
