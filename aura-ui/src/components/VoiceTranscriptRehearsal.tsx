import { useEffect, useRef, useState } from "react";
import {
  MAX_REHEARSAL_CHARS, rehearsalSelection, type RehearsalSource,
} from "../voice/rehearsalSelection";
import type { ReviewedTranscript } from "../voice/reviewTranscript";

export type VoiceTranscriptPlayback = {
  allowed: boolean; active: boolean; transcriptActive: boolean; message: string; error: boolean;
  play: (text: string) => void; stop: () => void;
};

export default function VoiceTranscriptRehearsal({ review, playback }: {
  review: ReviewedTranscript; playback: VoiceTranscriptPlayback;
}) {
  const [source, setSource] = useState<RehearsalSource>("current");
  const [selection, setSelection] = useState<{ review: ReviewedTranscript; start: number; end: number } | null>(null);
  const [open, setOpen] = useState(false);
  const field = useRef<HTMLTextAreaElement>(null);
  const text = source === "original" ? review.originalText ?? "" : review.text;
  const selected = selection?.review === review ? rehearsalSelection(review, source, selection.start, selection.end) : null;

  useEffect(() => {
    return playback.stop; // An edit, discard, or navigation ends the old audition.
  }, [review, playback.stop]);

  function previewRange() {
    const input = field.current;
    if (!input || input.value !== text) return;
    playback.stop();
    setSelection({ review, start: input.selectionStart, end: input.selectionEnd });
  }

  function changeSource(value: RehearsalSource) {
    playback.stop();
    setSelection(null);
    setSource(value);
  }

  return <details className="mt-2" onToggle={event => {
    setOpen(event.currentTarget.open);
    if (!event.currentTarget.open) { playback.stop(); setSelection(null); }
  }}>
    <summary className="cursor-pointer">Seçili ses metnini dinle</summary>
    {open && <div className="space-y-2">
      <p>Okumak istediğin kısmı seç. Yalnızca seçili metin yerel ses motoruna gider; sohbet başlatılmaz,
        mikrofon açılmaz ve komut çalıştırılmaz.</p>
      {review.originalText !== undefined && <label className="block">
        Seslendirilecek sürüm
        <select className="astral-pill ml-2" value={source} onChange={event => changeSource(
          event.currentTarget.value === "original" ? "original" : "current"
        )}>
          <option value="current">Düzeltilen metin</option>
          <option value="original">İlk algılanan metin</option>
        </select>
      </label>}
      <label className="block">
        Seslendirilecek kısmı seç
        <textarea readOnly ref={field} value={text} rows={3} className="mt-1 block w-full resize-y rounded border p-2"
          onSelect={event => {
            const { selectionStart: start, selectionEnd: end } = event.currentTarget;
            if (selection?.review === review && selection.start === start && selection.end === end) return;
            playback.stop();
            setSelection(null);
          }} />
      </label>
      <button type="button" className="astral-pill" onClick={previewRange}>Seçimi önizle</button>
      {selected && <p className="break-words whitespace-pre-wrap" aria-label="Seslendirilecek metin">{selected}</p>}
      <p className="text-xs">En fazla {MAX_REHEARSAL_CHARS} karakter.
        {!playback.allowed && " Dinlemek için sesi açıp etkin mikrofonu kapat."}</p>
      {playback.transcriptActive
        ? <button type="button" className="astral-pill" onClick={playback.stop}>Seçili metnin sesini durdur</button>
        : <button type="button" className="astral-pill" disabled={!selected || !playback.allowed || playback.active}
            onClick={() => {
              const input = field.current;
              if (!selected || !input || !playback.allowed || playback.active || document.hidden) return;
              // The explicit preview is the approved selection. A focus change
              // can collapse the native text caret without changing that preview.
              if (input.value !== text || selection?.review !== review) return;
              playback.play(selected);
            }}>Yalnız seçili kısmı seslendir</button>}
      {playback.message && <p role={playback.error ? "alert" : "status"}>{playback.message}</p>}
    </div>}
  </details>;
}
