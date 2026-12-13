import type { VoiceSessionState } from "../voice/sessionState";

export type HomeShortcut = "actions" | "documents";

export function homeShortcut(event: Pick<KeyboardEvent, "key" | "code" | "altKey" | "shiftKey" |
  "ctrlKey" | "metaKey" | "isComposing" | "repeat" | "defaultPrevented">,
  options: { modalOpen: boolean; editable: boolean }): HomeShortcut | null {
  if (options.modalOpen || options.editable || event.defaultPrevented || event.isComposing || event.repeat ||
    !event.altKey || !event.shiftKey || event.ctrlKey || event.metaKey) return null;
  if (event.code === "KeyK" || event.key.toLowerCase() === "k") return "actions";
  if (event.code === "KeyD" || event.key.toLowerCase() === "d") return "documents";
  return null;
}

export function homeSessionLabel(state: VoiceSessionState): string {
  switch (state) {
    case "idle": return "";
    case "listening": return "Dinliyorum.";
    case "processing": return "İsteğini işliyorum.";
    case "responding": return "Yanıtı hazırlıyorum.";
    case "speaking": return "Yanıtı seslendiriyorum.";
    case "awaiting_approval": return "Onay gerekiyor.";
    case "error": return "İşlem tamamlanamadı.";
  }
}
