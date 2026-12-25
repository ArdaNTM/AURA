import { useRef, useState, type FormEvent } from "react";
import {
  AuraApiError, forgetOwnerPreference, listOwnerPreferences,
  saveOwnerPreference, type OwnerPreference,
} from "../api/client";

export default function OwnerPreferencePanel() {
  const [records, setRecords] = useState<OwnerPreference[] | null>(null);
  const [topic, setTopic] = useState("");
  const [value, setValue] = useState("");
  const [revision, setRevision] = useState(0);
  const [forget, setForget] = useState<OwnerPreference | null>(null);
  const [feedback, setFeedback] = useState("");
  const [busy, setBusy] = useState(false);
  const lock = useRef(false);

  async function perform(action: () => Promise<void>) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setFeedback("");
    try {
      await action();
    } catch (error) {
      setFeedback(error instanceof AuraApiError && error.status === 409
        ? "Kayıt değişmiş. Listeyi yenile ve son sürümü düzenle."
        : error instanceof Error ? error.message : "Tercih işlemi tamamlanamadı.");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  function edit(record: OwnerPreference) {
    setTopic(record.topic);
    setValue(record.value ?? "");
    setRevision(record.revision);
    setForget(null);
  }

  function updateList(updated: OwnerPreference) {
    setRecords(current => [
      ...(current ?? []).filter(record => record.topic !== updated.topic),
      updated,
    ].sort((a, b) => a.topic.localeCompare(b.topic, "tr")));
  }

  function save(event: FormEvent) {
    event.preventDefault();
    if (!topic.trim() || !value.trim() || forget) return;
    void perform(async () => {
      const updated = await saveOwnerPreference(topic, value, revision);
      updateList(updated);
      edit(updated);
      setFeedback("Tercih kaydedildi.");
    });
  }

  return (
    <section className="astral-card" aria-label="Kişisel tercihler">
      <h3>Kişisel tercihler</h3>
      <p>Yalnız bu hesaba ait kayıtlar görünür. Tercihler işlem yapma yetkisi vermez.</p>
      <button type="button" className="astral-pill" disabled={busy}
        onClick={() => void perform(async () => setRecords(await listOwnerPreferences()))}>
        {records === null ? "Kayıtlarımı göster" : "Listeyi yenile"}
      </button>
      {records?.length === 0 && <p>Kayıtlı tercih yok.</p>}
      {records && <>
        <ul className="mt-2 space-y-3">
          {records.map(record => <li key={record.topic} className="rounded border border-cyan-900 p-2">
            <strong>{record.topic}</strong><p>{record.deleted ? "Unutuldu" : record.value}</p>
            <button type="button" className="astral-pill" disabled={busy}
              onClick={() => edit(record)}>{record.deleted ? "Yeni değer ekle" : "Düzenle"}</button>
            {!record.deleted && <button type="button" className="astral-pill" disabled={busy}
              onClick={() => { setForget(record); setFeedback(""); }}>Unut</button>}
          </li>)}
        </ul>
        <form className="mt-3 space-y-2" onSubmit={save}>
          <label className="block">Konu
            <input maxLength={64} value={topic} readOnly={revision > 0}
              onChange={event => setTopic(event.target.value)} className="ml-1 rounded bg-slate-950 p-1" />
          </label>
          <label className="block">Tercih
            <input maxLength={500} value={value}
              onChange={event => setValue(event.target.value)} className="ml-1 rounded bg-slate-950 p-1" />
          </label>
          <button type="submit" className="astral-pill" disabled={busy || Boolean(forget) || !topic.trim() || !value.trim()}>Kaydet</button>
          <button type="button" className="astral-pill" disabled={busy}
            onClick={() => { setTopic(""); setValue(""); setRevision(0); setForget(null); }}>Yeni kayıt</button>
        </form>
      </>}
      {forget && <div role="group" aria-label="Unutma onayı" className="mt-3 rounded border border-amber-900 p-2">
        <p>“{forget.topic}” tercihini unutmak istiyor musun?</p>
        <button type="button" className="astral-pill" disabled={busy} onClick={() => void perform(async () => {
          const updated = await forgetOwnerPreference(forget.topic, forget.revision);
          updateList(updated);
          if (topic === updated.topic) edit(updated);
          setForget(null);
          setFeedback("Tercih unutuldu.");
        })}>Unutmayı onayla</button>
        <button type="button" className="astral-pill" disabled={busy} onClick={() => setForget(null)}>Vazgeç</button>
      </div>}
      <p role="status">{feedback}</p>
    </section>
  );
}
