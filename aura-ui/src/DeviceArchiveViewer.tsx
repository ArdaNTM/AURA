import { useEffect, useRef, useState } from "react";
import { MAX_ARCHIVE_BYTES, openAccountArchive, validArchivePassphrase, type AccountSnapshot } from "./devices/accountArchive.ts";
import DeviceArchiveTaskCopy from "./DeviceArchiveTaskCopy.tsx";

export default function DeviceArchiveViewer({ available, getKey, onInvalidKey }: {
  available: boolean; getKey: () => string; onInvalidKey: () => void;
}) {
  const [file, setFile] = useState<File | null>(null);
  const [phrase, setPhrase] = useState("");
  const [snapshot, setSnapshot] = useState<AccountSnapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const epoch = useRef(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => () => { epoch.current += 1; }, []);

  function reset() {
    epoch.current += 1;
    setBusy(false); setSnapshot(null); setPhrase(""); setNotice(""); setFile(null);
    if (input.current) input.current.value = "";
  }

  async function open() {
    if (!file || busy || !validArchivePassphrase(phrase)) return;
    const run = ++epoch.current;
    setBusy(true); setSnapshot(null); setNotice(""); setPhrase("");
    try {
      if (file.size < 1 || file.size > MAX_ARCHIVE_BYTES) throw new Error();
      const raw = await file.text();
      if (run !== epoch.current) return;
      const data = await openAccountArchive(raw, phrase);
      if (run === epoch.current) setSnapshot(data);
    } catch {
      if (run === epoch.current) setNotice("Arşiv açılamadı. Dosyayı ve parolayı kontrol et.");
    } finally { if (run === epoch.current) setBusy(false); }
  }

  return <details className="mt-4 space-y-3" onToggle={event => { if (!event.currentTarget.open) reset(); }}>
    <summary className="cursor-pointer">Şifreli arşivi bu cihazda aç</summary>
    <p className="text-sm text-cyan-200/80">Dosya yalnızca bu tarayıcıda açılır ve görünüm kapatılınca temizlenir.
      Hesabına otomatik geri yükleme yapılmaz.</p>
    <label className="block">Şifreli AURA dosyası <input ref={input} type="file" accept=".aura-archive,application/json"
      onChange={event => {
        epoch.current += 1;
        setFile(event.currentTarget.files?.[0] ?? null);
        setPhrase(""); setSnapshot(null); setBusy(false); setNotice("");
      }} /></label>
    <label className="block">Arşiv açma parolası <input type="password" autoComplete="off" maxLength={256}
      value={phrase} onChange={event => setPhrase(event.currentTarget.value)} /></label>
    <button className="astral-pill" type="button" disabled={!file || busy || !validArchivePassphrase(phrase)}
      onClick={() => void open()}>{busy ? "Arşiv açılıyor…" : "Arşivi aç"}</button>{" "}
    <button className="astral-pill" type="button" onClick={reset}>Arşivi ve parolayı temizle</button>
    <p aria-live="polite">{notice}</p>
    {snapshot && <div role="group" aria-label="Yerel arşiv içeriği" className="break-words space-y-2">
      {snapshot.tasks && <div><h3>Kişisel görevler</h3><ul>{snapshot.tasks.map((task, i) =>
        <li key={i}>{task.completed ? "Tamamlandı: " : "Açık: "}{task.title}</li>)}</ul></div>}
      {snapshot.clips && <div><h3>Kayıtlı konuşmalar</h3>{snapshot.clips.map((clip, i) =>
        <article className="whitespace-pre-wrap" key={i}><p>{clip.message}</p><p>{clip.answer}</p></article>)}</div>}
      {snapshot.tasks && <DeviceArchiveTaskCopy tasks={snapshot.tasks} available={available}
        getKey={getKey} onInvalidKey={onInvalidKey} />}
    </div>}
  </details>;
}
