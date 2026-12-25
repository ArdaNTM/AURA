import TranscriptTaskReview from "./TranscriptTaskReview";
import { appendReviewedTranscript, voiceHudShortcut, type ReviewedTranscript, type VoiceHudShortcut } from "../voice/reviewTranscript";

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

export default function VoiceTranscriptReview({ pending, draft, blocked, onEdit, onInsert, onDiscard, onShortcut }: {
  pending: ReviewedTranscript;
  draft: string;
  blocked: boolean;
  onEdit: (text: string) => void;
  onInsert: () => void;
  onDiscard: () => void;
  onShortcut: (shortcut: VoiceHudShortcut) => void;
}) {
  const shortcut = voiceHudShortcut(pending.text);
  const canInsert = appendReviewedTranscript(draft, pending.text) !== null;
  const hasDraft = Boolean(draft.trim());
  return (
    <section className="astral-card" aria-label="Ses metnini incele">
      <div role="status">{CAPTURE_LABELS[pending.source]} · Ses metni onay bekliyor</div>
      <label className="block">
        <span className="text-sm">Algılanan metni düzenle</span>
        <textarea value={pending.text} onChange={event => onEdit(event.currentTarget.value)}
          rows={3} className="mt-1 block w-full resize-y rounded border p-2" />
      </label>
      {!canInsert && pending.text.trim() && <p role="status">Taslağa sığması için ses metnini kısalt.</p>}
      <p>Bu metin gönderilmedi. {hasDraft ? "Yazdığın metin komut alanında duruyor." : "Komut alanına alıp düzenleyebilirsin."}</p>
      {pending.source !== "microphone" && <p><small>Yeni konuşmalar incelemekte olduğun metni değiştirmez.</small></p>}
      <div className="astral-chips">
        <button type="button" className="astral-pill" disabled={blocked || !canInsert} onClick={onInsert}>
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
