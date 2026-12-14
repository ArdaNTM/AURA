import { useCallback, useId, useRef, useState } from "react";
import TranscriptTaskReview from "./TranscriptTaskReview";
import VoiceTranscriptRehearsal, { type VoiceTranscriptPlayback } from "./VoiceTranscriptRehearsal";
import { correctedVoiceReview, MAX_VOICE_REVIEW_EDIT_LENGTH, originalVoiceReview, voiceHudShortcut, type ReviewedTranscript, type VoiceHudShortcut } from "../voice/reviewTranscript";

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

export default function VoiceTranscriptReview({ pending, hasDraft, blocked, onSend, onSendShort, onEdit, onInsert, onDiscard, onShortcut, playback }: {
  pending: ReviewedTranscript;
  hasDraft: boolean;
  blocked: boolean;
  onSend: (reviewed: ReviewedTranscript) => void;
  onSendShort?: (reviewed: ReviewedTranscript) => void;
  onEdit: (reviewed: ReviewedTranscript, corrected: ReviewedTranscript) => void;
  onInsert: () => void;
  onDiscard: () => void;
  onShortcut: (shortcut: VoiceHudShortcut) => void;
  playback: VoiceTranscriptPlayback;
}) {
  const shortcut = voiceHudShortcut(pending.text);
  const wasCorrected = pending.originalText !== undefined;
  const keyboardHelp = useId();
  const editorHelp = useId();
  const [edit, setEdit] = useState<string | null>(null);
  const reviewText = useRef<HTMLDivElement>(null);
  const editButton = useRef<HTMLButtonElement>(null);
  const focusEditor = useCallback((element: HTMLTextAreaElement | null) => element?.focus(), []);
  const corrected = edit === null ? null : correctedVoiceReview(pending, edit);

  function cancelEdit() {
    setEdit(null);
    requestAnimationFrame(() => editButton.current?.focus());
  }

  return (
    <section className="astral-card" aria-label="Ses metnini incele">
      <div role="status">{CAPTURE_LABELS[pending.source]} · {wasCorrected ? "Düzeltilen ses metni onay bekliyor" : "Ses metni onay bekliyor"}</div>
      {edit !== null ? <div className="space-y-2">
        <label className="block">
          Ses metnini düzelt
          <textarea ref={focusEditor} value={edit} rows={4} aria-describedby={editorHelp}
            className="mt-1 block w-full resize-y rounded border border-cyan-800 bg-slate-950 p-2 text-base text-slate-100"
            onChange={event => setEdit(event.currentTarget.value)} />
        </label>
        <p id={editorHelp}>Bu düzenleme yalnızca inceleme kartında kalır; AURA’ya gönderilmez.
          {hasDraft && " Yazılı taslağın değişmez."}</p>
        {edit.trim().length > MAX_VOICE_REVIEW_EDIT_LENGTH &&
          <p role="status">Metni {MAX_VOICE_REVIEW_EDIT_LENGTH} karaktere kısalt.</p>}
        <div className="astral-chips">
          <button type="button" className="astral-pill" disabled={blocked || !corrected}
            onClick={() => {
              if (!corrected || blocked) return;
              onEdit(pending, corrected);
              setEdit(null);
              requestAnimationFrame(() => reviewText.current?.focus());
            }}>Düzeltmeyi uygula</button>
          <button type="button" className="astral-pill" onClick={cancelEdit}>Düzenlemeyi iptal et</button>
        </div>
      </div> : <>
        <div ref={reviewText} role="region" aria-label="Algılanan ses metni" aria-describedby={keyboardHelp} tabIndex={0}
          className="max-h-28 overflow-auto whitespace-pre-wrap break-words focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2">{pending.text}</div>
        <p id={keyboardHelp} className="sr-only">Metni ok tuşlarıyla kaydırabilir, Tab ile seçeneklere geçebilirsin.</p>
        <p>Bu metin gönderilmedi. {hasDraft ? "Yazdığın taslak korunuyor. Ses metnini önce komut alanına ekleyebilirsin." : "Komut alanına alıp düzenleyebilirsin."}</p>
        {pending.source !== "microphone" && <p><small>Yeni konuşmalar incelemekte olduğun metni değiştirmez.</small></p>}
        <div className="astral-chips">
          {!hasDraft && <button type="button" className="astral-pill" disabled={blocked}
            onClick={() => onSend(pending)}>Bu metni gönder</button>}
          {!hasDraft && onSendShort && pending.text.trim().length <= 500 && <button type="button"
            className="astral-pill" disabled={blocked}
            title="Yalnız bu metne kısa cevap verir; görev başlatmaz ve hafıza kullanmaz."
            onClick={event => { if (event.nativeEvent.isTrusted) onSendShort(pending); }}>Kısa sesli yanıt iste</button>}
          <button ref={editButton} type="button" className="astral-pill" disabled={blocked}
            onClick={() => setEdit(pending.text)}>Ses metnini düzelt</button>
          {wasCorrected && <button type="button" className="astral-pill" disabled={blocked}
            onClick={() => {
              if (blocked) return;
              onEdit(pending, originalVoiceReview(pending));
              requestAnimationFrame(() => reviewText.current?.focus());
            }}>İlk algılanan metne dön</button>}
          <button type="button" className="astral-pill" disabled={blocked} onClick={onInsert}>
            {hasDraft ? "Komut alanına ekle" : "Komut alanına al"}
          </button>
          {shortcut && <button type="button" className="astral-pill" disabled={blocked} onClick={() => onShortcut(shortcut)}>
            Yerel kısayol: {SHORTCUT_LABELS[shortcut]}
          </button>}
          <button type="button" className="astral-pill" onClick={onDiscard}>Ses metnini bırak</button>
        </div>
        {wasCorrected && <details className="mt-2">
          <summary className="cursor-pointer">İlk metinle karşılaştır</summary>
          <p>Bu, mikrofonun ilk algıladığı metin. Karşılaştırmak, düzeltmeni değiştirmez ve hiçbir şey göndermez.</p>
          <div role="region" aria-label="İlk algılanan ses metni" aria-describedby={keyboardHelp} tabIndex={0}
            className="max-h-28 overflow-auto whitespace-pre-wrap break-words focus-visible:outline focus-visible:outline-2 focus-visible:outline-offset-2">{pending.originalText}</div>
        </details>}
        <VoiceTranscriptRehearsal key={pending.text + "\0" + pending.originalText} review={pending} playback={playback} />
        {!blocked && <TranscriptTaskReview text={pending.text} />}
      </>}
    </section>
  );
}
