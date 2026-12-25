import { useRef, useState } from "react";
import { reviseMeetingDraft, type EditableMeetingDraft, type MeetingRevisionField } from "../api/client";

export default function MeetingDraftEditor({ initial }: { initial: EditableMeetingDraft }) {
  const [draft, setDraft] = useState(initial);
  const [date, setDate] = useState(initial.date);
  const [body, setBody] = useState(initial.body);
  const [amounts, setAmounts] = useState("");
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);

  async function apply(field: MeetingRevisionField, value: string) {
    if (lock.current || !value.trim()) return;
    lock.current = true;
    setBusy(true);
    try {
      const result = await reviseMeetingDraft(draft.revision, field, value);
      setMessage(result.reply);
      if (!result.editable) return;
      setDraft(result.editable);
      setDate(result.editable.date);
      if (field !== "date" || body === draft.body) setBody(result.editable.body);
      if (field === "amounts") setAmounts("");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "Taslak güncellenemedi.");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return (
    <fieldset disabled={busy} className="mt-3 space-y-3 rounded border border-cyan-900 p-3 text-xs">
      <legend>Gönderilmemiş davet taslağı</legend>
      <p>Toplantı daveti · {draft.date} · {draft.minutes} dakika</p>
      <label className="block">
        Davet metni
        <textarea rows={5} value={body} onChange={(event) => setBody(event.target.value)} maxLength={2000}
          className="mt-1 block w-full resize-y rounded border border-cyan-900 bg-slate-950 p-2 text-slate-100" />
      </label>
      <button type="button" className="text-cyan-300" disabled={!body.trim() || body === draft.body}
        onClick={() => void apply("body", body)}>Metni taslağa kaydet</button>
      <details>
        <summary>Tarih veya hesap girdilerini düzelt</summary>
        <div className="mt-2 flex flex-wrap items-end gap-3">
          <label>Tarih <input type="date" value={date} onChange={(event) => setDate(event.target.value)}
            className="ml-1 rounded bg-slate-950 p-1" /></label>
          <button type="button" className="text-cyan-300" disabled={!date || date === draft.date}
            onClick={() => void apply("date", date)}>Yalnız tarihi güncelle</button>
        </div>
        <div className="mt-2 flex flex-wrap items-end gap-3">
          <label>Dakika girdileri <input value={amounts} placeholder="18 + 24" maxLength={60}
            onChange={(event) => setAmounts(event.target.value)} className="ml-1 rounded bg-slate-950 p-1" /></label>
          <button type="button" className="text-cyan-300" disabled={!amounts.trim()}
            onClick={() => void apply("amounts", amounts)}>Hesabı ve bağlı taslağı yenile</button>
        </div>
        <p>Hesap değişirse bu davet metni yeniden oluşturulur.</p>
      </details>
      <p role="status">{message}</p>
    </fieldset>
  );
}
