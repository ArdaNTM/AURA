import { useState } from "react";

type Clip = { id: string; message: string; answer: string };

export function DeviceSavedClipEditor({ clip, disabled, submit }: {
  clip: Clip; disabled: boolean; submit: (replacement: Clip) => void;
}) {
  const [draft, setDraft] = useState<Clip | null>(null);
  const [review, setReview] = useState<Clip | null>(null);
  function close() { setDraft(null); setReview(null); }
  if (!draft) return <button type="button" className="astral-pill" disabled={disabled}
    onClick={() => setDraft(clip)}>Kaydı düzelt</button>;
  const bytes = new TextEncoder();
  const valid = draft.message.trim() && draft.answer.trim() &&
    (draft.message !== clip.message || draft.answer !== clip.answer) &&
    bytes.encode(draft.message).length <= 4000 && bytes.encode(draft.answer).length <= 12000 &&
    ![draft.message, draft.answer].some(value => /\x00|aura-web-[A-Za-z0-9_-]{43}/.test(value));
  return <section className="basis-full space-y-2 border border-cyan-900/70 p-3" aria-label="Kayıt düzeltme">
    {!review ? <>
      <label className="grid gap-1">Kayıttaki soru
        <textarea disabled={disabled} value={draft.message} maxLength={4000}
          className="rounded border border-cyan-900 bg-slate-950 p-2"
          onChange={event => setDraft({ ...draft, message: event.target.value })} /></label>
      <label className="grid gap-1">Kayıttaki yanıt
        <textarea disabled={disabled} value={draft.answer} maxLength={12000}
          className="rounded border border-cyan-900 bg-slate-950 p-2"
          onChange={event => setDraft({ ...draft, answer: event.target.value })} /></label>
      <button type="button" className="astral-pill" disabled={disabled || !valid}
        onClick={() => setReview(draft)}>Düzeltilmiş kaydı incele</button>
    </> : <>
      <p>Onaylarsan aynı hesaptaki eski kaydın yerine bu metin geçer. Eski kayıt için seçilen alıntılar artık geçersiz olur.</p>
      <p className="break-all">Soru: {review.message}</p><p className="break-all">Yanıt: {review.answer}</p>
      <button type="button" className="astral-pill" disabled={disabled} onClick={() => {
        if (review !== draft || !valid) return;
        submit(review);
        close();
      }}>Düzeltilmiş kayıtla değiştir</button>{" "}
      <button type="button" className="astral-pill" disabled={disabled}
        onClick={() => setReview(null)}>Düzenlemeye dön</button>
    </>}
    {" "}<button type="button" className="astral-pill" disabled={disabled} onClick={close}>Düzeltmeden vazgeç</button>
  </section>;
}
