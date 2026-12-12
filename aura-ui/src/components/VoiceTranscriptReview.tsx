import TranscriptTaskReview from "./TranscriptTaskReview";
import { voiceHudShortcut, type ReviewedTranscript, type VoiceHudShortcut } from "../voice/reviewTranscript";

const CAPTURE_LABELS = {
  microphone: "Mikrofon",
  continuous: "Sürekli dinleme",
  "full-duplex": "Çift yönlü ses",
};

const SHORTCUT_LABELS = {
  status: "Sistem durumunu göster",
  capabilities: "Yetenek merkezini aç",
  hud: "Ana ekrana dön",
};

export default function VoiceTranscriptReview({ pending, hasDraft, blocked, onSend, onInsert, onDiscard, onShortcut }: {
  pending: ReviewedTranscript;
  hasDraft: boolean;
  blocked: boolean;
  onSend: (reviewed: ReviewedTranscript) => void;
  onInsert: () => void;
  onDiscard: () => void;
  onShortcut: (shortcut: VoiceHudShortcut) => void;
}) {
  const shortcut = voiceHudShortcut(pending.text);
  return (
    <section className="astral-card" aria-label="Ses metnini incele">
      <div role="status">{CAPTURE_LABELS[pending.source]} · Ses metni onay bekliyor</div>
      <p className="max-h-28 overflow-auto whitespace-pre-wrap break-words">{pending.text}</p>
      <p>Bu metin gönderilmedi. {hasDraft ? "Yazdığın taslak korunuyor. Ses metnini önce komut alanına ekleyebilirsin." : "Komut alanına alıp düzenleyebilirsin."}</p>
      {pending.source !== "microphone" && <p><small>Yeni konuşmalar incelemekte olduğun metni değiştirmez.</small></p>}
      <div className="astral-chips">
        {!hasDraft && <button type="button" className="astral-pill" disabled={blocked}
          onClick={() => onSend(pending)}>Bu metni gönder</button>}
        <button type="button" className="astral-pill" disabled={blocked} onClick={onInsert}>
          {hasDraft ? "Komut alanına ekle" : "Komut alanına al"}
        </button>
        {shortcut && <button type="button" className="astral-pill" disabled={blocked} onClick={() => onShortcut(shortcut)}>
          Yerel kısayol: {SHORTCUT_LABELS[shortcut]}
        </button>}
        <button type="button" className="astral-pill" onClick={onDiscard}>Ses metnini bırak</button>
      </div>
      {!blocked && <TranscriptTaskReview text={pending.text} />}
    </section>
  );
}
