import { useEffect, useRef } from "react";
import type { DrawerSection } from "./SystemDrawer";
import { homeShortcut } from "./homeShortcuts";

interface HomeActionsProps {
  modalOpen: boolean;
  speechEnabled: boolean;
  approvalCount: number;
  capabilityView: boolean;
  onSpeechToggle: () => void;
  onOpen: (section: DrawerSection) => void;
  onSwitchView: () => void;
}

export default function HomeActions({
  modalOpen, speechEnabled, approvalCount, capabilityView, onSpeechToggle, onOpen, onSwitchView,
}: HomeActionsProps) {
  const panel = useRef<HTMLDetailsElement>(null);
  const summary = useRef<HTMLElement>(null);

  useEffect(() => {
    function onKey(event: KeyboardEvent) {
      const current = panel.current;
      if (!current || modalOpen) return;
      if (event.key === "Escape" && current.open && current.contains(document.activeElement)) {
        event.preventDefault();
        current.open = false;
        summary.current?.focus();
        return;
      }
      const editable = event.target instanceof Element &&
        Boolean(event.target.closest("input, textarea, select, [role='textbox'], [contenteditable]:not([contenteditable='false'])"));
      const shortcut = homeShortcut(event, { modalOpen, editable });
      if (shortcut === "actions") {
        event.preventDefault();
        current.open = !current.open;
        summary.current?.focus();
      } else if (shortcut === "documents") {
        event.preventDefault();
        current.open = false;
        // Only reveals the established local preview. It never requests a file
        // or transfers a document without further user input.
        summary.current?.focus();
        onOpen("documents");
      }
    }
    function onPointer(event: PointerEvent) {
      const current = panel.current;
      if (current?.open && event.target instanceof Node && !current.contains(event.target)) current.open = false;
    }
    window.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      window.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [modalOpen, onOpen]);

  function openSection(section: DrawerSection) {
    if (panel.current) panel.current.open = false;
    summary.current?.focus();
    onOpen(section);
  }

  return <details className="aura-home-actions" ref={panel}>
    <summary ref={summary} aria-label="Kısayollar" aria-keyshortcuts="Alt+Shift+K" title="Kısayollar (Alt+Shift+K)">
      <span aria-hidden="true">···</span>
      {approvalCount > 0 && <span className="aura-home-badge" aria-hidden="true">{approvalCount}</span>}
    </summary>
    <div className="aura-home-action-list" aria-label="Kısayol seçenekleri">
      <button type="button" onClick={() => openSection("documents")} aria-keyshortcuts="Alt+Shift+D">
        Yerel dosya aç <kbd>Alt+Shift+D</kbd>
      </button>
      <button type="button" onClick={() => openSection("voice")}>Sohbet ve ses</button>
      <button type="button" onClick={() => openSection("image")}>Görüntü stüdyosu</button>
      <button type="button" onClick={() => openSection("agenda")}>Ajanda</button>
      <button type="button" onClick={() => openSection("evolution")}>Evrim önerileri</button>
      <button type="button" onClick={() => openSection("system")}>
        Sistem ve onaylar{approvalCount > 0 ? ` (${approvalCount})` : ""}
      </button>
      <button type="button" onClick={() => {
        if (panel.current) panel.current.open = false;
        summary.current?.focus();
        onSwitchView();
      }}>{capabilityView ? "Sohbete dön" : "Yetenek merkezi"}</button>
      <button type="button" aria-pressed={speechEnabled} onClick={onSpeechToggle}>
        {speechEnabled ? "Sesli yanıtı kapat" : "Sesli yanıtı aç"}
      </button>
      <a href="./recovery.html">Arayüzü kurtar</a>
    </div>
  </details>;
}
