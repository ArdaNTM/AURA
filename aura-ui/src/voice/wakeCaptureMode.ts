export type WakeIntent = "manual" | "acoustic";

type AcousticReadiness = { enabled: boolean; available: boolean };

/** A wake request never falls back to general-purpose speech recognition. */
export function captureMode(status: AcousticReadiness, intent: WakeIntent): WakeIntent {
  if (intent === "acoustic") {
    if (!status.enabled || !status.available) {
      throw new Error("Yerel Hey AURA modeli hazır değil. Mikrofon açılmadı.");
    }
    return "acoustic";
  }
  if (status.enabled) {
    throw new Error(status.available
      ? "Bu kurulum için Hey AURA mikrofon onayı ayrı verilmeli."
      : "Yerel uyandırma sağlayıcısı hazır değil.");
  }
  return "manual";
}
