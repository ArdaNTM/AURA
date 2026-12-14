import { useId, useRef, useState } from "react";
import { makeVisualNote, type VisualNote, type VisualNoteSave } from "./visualNote";

export default function VisualNoteReview({ description, getKey, disabled, save }: {
  description: string;
  getKey: () => string;
  disabled: boolean;
  save: (note: VisualNote, key: string) => Promise<VisualNoteSave>;
}) {
  const id = useId();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState("");
  const [review, setReview] = useState(description);
  const [preview, setPreview] = useState<VisualNote | null>(null);
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<VisualNoteSave | null>(null);
  const inFlight = useRef(false);
  const sourceKey = useRef("");
  const locked = result === "saved" || result === "uncertain";

  function reset() {
    setOpen(false);
    setTitle("");
    setReview(description);
    setPreview(null);
    setResult(null);
    sourceKey.current = "";
  }

  function showPreview() {
    if (disabled || inFlight.current || locked || getKey() !== sourceKey.current) return;
    const note = makeVisualNote(title, review, sourceKey.current);
    if (!note) { setResult("rejected"); return; }
    setResult(null);
    setPreview(note);
  }

  async function confirm() {
    const key = getKey();
    if (document.hidden || disabled || inFlight.current || locked || !preview || key !== sourceKey.current) return;
    const liveNote = makeVisualNote(title, review, key);
    if (!liveNote || liveNote.message !== preview.message || liveNote.answer !== preview.answer) return;
    inFlight.current = true;
    setPending(true);
    try {
      setResult(await save(liveNote, key));
    } catch {
      setResult("uncertain");
    } finally {
      inFlight.current = false;
      setPending(false);
      setPreview(null);
    }
  }

  return <section aria-label="Görsel notu" className="space-y-2">
    {!open && <button type="button" className="astral-pill" disabled={disabled}
      onClick={() => { sourceKey.current = getKey(); setOpen(true); }}>Görsel notu hazırla</button>}
    {open && !locked && <>
      <p className="text-sm">Açıklamayı düzeltip bir başlık ver. Onaylarsan yalnızca metin hesabına kaydolur.
        Fotoğraf kaydedilmez; not sohbet mesajı olarak gönderilmez.</p>
      <div className="grid gap-1">
        <label htmlFor={id + "-title"}>Görsel notu başlığı</label>
        <input id={id + "-title"} type="text" maxLength={140} className="rounded bg-slate-950 p-2" value={title} disabled={pending}
          onChange={event => { setTitle(event.target.value); setPreview(null); setResult(null); }} />
      </div>
      <div className="grid gap-1">
        <label htmlFor={id + "-body"}>Görsel notu metni</label>
        <textarea id={id + "-body"} maxLength={2000} rows={4} className="rounded bg-slate-950 p-2" value={review} disabled={pending}
          onChange={event => { setReview(event.target.value); setPreview(null); setResult(null); }} />
      </div>
      <button type="button" className="astral-pill" disabled={pending || disabled || !title.trim() || !review.trim()}
        onClick={showPreview}>Kaydedilecek notu önizle</button>
      <button type="button" className="astral-pill" disabled={pending} onClick={reset}>Not taslağını kaldır</button>
      {preview && <section aria-label="Kaydedilecek görsel notu" className="space-y-2 rounded border border-cyan-900/70 p-2">
        <p className="font-semibold">{preview.message}</p>
        <p className="whitespace-pre-wrap break-words">{preview.answer}</p>
        <button type="button" className="astral-pill" disabled={pending || disabled}
          onClick={() => void confirm()}>Onayla ve hesabıma kaydet</button>
      </section>}
    </>}
    {result && <p role="status" className="text-sm">{
      result === "saved" ? "Görsel notu hesabına kaydedildi. Aynı hesabın diğer cihazlarından açabilirsin."
        : result === "uncertain" ? "Kaydın sonucu bilinmiyor. Yeniden denemeden önce hesabındaki kayıtları açıp kontrol et."
        : result === "unavailable" ? "Hesap kaydı şu anda başlatılamadı. Diğer işlem bitince tekrar önizle."
        : "Görsel notu kaydedilemedi. Başlığı, metni ve gizli bilgi içermediğini kontrol et."
    }</p>}
  </section>;
}
