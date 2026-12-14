import { useEffect, useRef, useState } from "react";

import DeviceArchiveViewer from "./DeviceArchiveViewer.tsx";
import { sealAccountArchive, validArchivePassphrase, type AccountSnapshot as Snapshot } from "./devices/accountArchive.ts";
const routes = { tasks: "/chat/tasks/list", clips: "/chat/saved/list" } as const;
const deviceKey = /^aura-web-[A-Za-z0-9_-]{43}$/;
const protectedText = /(?:aura-web-|aura-chat-)[A-Za-z0-9_-]{32,}/;
const encoder = new TextEncoder();

function isText(value: unknown, limit: number, currentKey: string): value is string {
  return typeof value === "string" && value.length <= limit && !!value.trim()
    && encoder.encode(value).byteLength <= limit && !protectedText.test(value) && !value.includes(currentKey);
}

async function readList(response: Response, maxBytes: number): Promise<Record<string, unknown>> {
  const reader = response.body?.getReader();
  if (!reader) throw new Error();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let raw = "";
  let size = 0;
  try {
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.byteLength;
      if (size > maxBytes) throw new Error();
      raw += decoder.decode(value, { stream: true });
    }
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
  const parsed = JSON.parse(raw + decoder.decode());
  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) throw new Error();
  return parsed;
}

export default function DeviceDataExport({ available, getKey, onInvalidKey }: {
  available: boolean; getKey: () => string; onInvalidKey: () => void;
}) {
  const [scope, setScope] = useState({ clips: false, tasks: false });
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [phrase, setPhrase] = useState("");
  const [confirmPhrase, setConfirmPhrase] = useState("");
  const request = useRef<AbortController | null>(null);
  const reviewed = useRef<{ data: Snapshot; key: string } | null>(null);
  const links = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const urls = links.current;
    return () => {
      request.current?.abort();
      request.current = null;
      reviewed.current = null;
      for (const [url, timer] of urls) { clearTimeout(timer); URL.revokeObjectURL(url); }
      urls.clear();
    };
  }, []);

  function clear() {
    request.current?.abort();
    request.current = null;
    reviewed.current = null;
    setSnapshot(null);
    setPhrase(""); setConfirmPhrase("");
    setBusy(false);
    setNotice("");
  }

  async function prepare() {
    if (!available || request.current || (!scope.tasks && !scope.clips)) return;
    const key = getKey();
    if (!deviceKey.test(key)) { setNotice("Önce geçerli cihaz anahtarını gir."); return; }
    reviewed.current = null;
    setSnapshot(null);
    const ctrl = new AbortController();
    request.current = ctrl;
    setBusy(true);
    setNotice("");
    const timeout = setTimeout(() => ctrl.abort(), 15000);
    try {
      const data: Snapshot = { version: 1 };
      for (const kind of (["clips", "tasks"] as const)) {
        if (!scope[kind]) continue;
        const response = await fetch(routes[kind], {
          method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: ctrl.signal,
          headers: { "Content-Type": "application/json", "Authorization": "Bearer " + key }, body: "{}",
        });
        if (request.current !== ctrl || getKey() !== key) return;
        if (response.status === 401) { onInvalidKey(); return; }
        if (!response.ok) throw new Error();
        const body = await readList(response, kind === "clips" ? 600000 : 96000);
        const rows = kind === "clips" ? body.snippets : body.tasks;
        if (!Array.isArray(rows) || rows.length > (kind === "clips" ? 24 : 64)) throw new Error();
        if (kind === "clips") {
          data.clips = rows.map(row => {
            if (!row || !isText(row.message, 4000, key) || !isText(row.answer, 12000, key)) throw new Error();
            return { message: row.message, answer: row.answer };
          });
        } else {
          data.tasks = rows.map(row => {
            if (!row || !isText(row.title, 640, key) || typeof row.completed !== "boolean") throw new Error();
            return { title: row.title, completed: row.completed };
          });
        }
      }
      if (request.current !== ctrl || ctrl.signal.aborted || getKey() !== key) return;
      reviewed.current = { data, key };
      setSnapshot(data);
    } catch {
      if (request.current === ctrl) setNotice("Dışa aktarım hazırlanamadı. Seçili listeleri kontrol edip tekrar dene.");
    } finally {
      clearTimeout(timeout);
      if (request.current === ctrl) { request.current = null; setBusy(false); }
    }
  }

  function save(raw: string, filename: string) {
    const blob = new Blob([raw], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = filename;
    document.body.append(link);
    try { link.click(); }
    finally {
      link.remove();
      links.current.set(url, setTimeout(() => {
        URL.revokeObjectURL(url);
        links.current.delete(url);
      }, 1000));
    }
    clear();
    setNotice("İndirme tarayıcıya iletildi.");
  }

  function download() {
    const ready = reviewed.current;
    if (!available || !ready || request.current || getKey() !== ready.key) return;
    save(JSON.stringify(ready.data, null, 2) + "\n", "aura-hesap-kayitlari.json");
  }

  async function downloadEncrypted() {
    const ready = reviewed.current;
    if (!available || !ready || request.current || getKey() !== ready.key
        || !validArchivePassphrase(phrase) || phrase !== confirmPhrase) return;
    const token = new AbortController();
    request.current = token;
    setBusy(true); setNotice(""); setPhrase(""); setConfirmPhrase("");
    try {
      const raw = await sealAccountArchive(ready.data, phrase);
      if (request.current !== token || reviewed.current !== ready || getKey() !== ready.key) return;
      save(raw, "aura-hesap-kayitlari.aura-archive");
    } catch {
      if (request.current === token) setNotice("Şifreli arşiv hazırlanamadı. Bu tarayıcıda HTTPS bağlantısını ve parolanı denetle.");
    } finally {
      if (request.current === token) { request.current = null; setBusy(false); }
    }
  }

  return <><details className="mt-5 space-y-3" aria-label="Hesap verilerini dışa aktar"
    onToggle={event => { if (!event.currentTarget.open) clear(); }}>
    <summary className="cursor-pointer">Hesap verilerini dışa aktar</summary>
    <p className="text-sm text-cyan-200/80">
      Seçilen kayıtlar bu cihazda indirilir. Geçici sohbet, cihaz anahtarları ve oturumlar eklenmez.
    </p>
    <div className="flex flex-wrap gap-3">
      {(["clips", "tasks"] as const).map(kind => <label key={kind}>
        <input type="checkbox" checked={scope[kind]} onChange={event => {
          const checked = event.currentTarget.checked;
          clear(); setScope(previous => ({ ...previous, [kind]: checked }));
        }} /> {kind === "clips" ? "Kayıtlı konuşmaları ekle" : "Kişisel görevleri ekle"}
      </label>)}
    </div>
    <button className="astral-pill" type="button" disabled={!available || busy || (!scope.tasks && !scope.clips)}
      onClick={() => void prepare()}>{busy ? "Dışa aktarım hazırlanıyor…" : "Dışa aktarımı hazırla"}</button>
    {snapshot && <div className="space-y-2" role="group" aria-label="Hazırlanan dışa aktarım">
      {snapshot.clips && <p>Kayıtlı konuşma: {snapshot.clips.length}</p>}
      {snapshot.tasks && <p>Kişisel görev: {snapshot.tasks.length}</p>}
      <p className="text-sm">Arşiv için başka bir yerde kullanmadığın, en az 16 karakterli güçlü bir parola seç. AURA parolayı saklamaz.</p>
      <label className="block">Yeni arşiv parolası <input type="password" autoComplete="new-password" maxLength={256}
        value={phrase} onChange={event => setPhrase(event.currentTarget.value)} /></label>
      <label className="block">Arşiv parolasını doğrula <input type="password" autoComplete="new-password" maxLength={256}
        value={confirmPhrase} onChange={event => setConfirmPhrase(event.currentTarget.value)} /></label>
      <button className="astral-pill" type="button" disabled={busy || !validArchivePassphrase(phrase) || phrase !== confirmPhrase}
        onClick={() => void downloadEncrypted()}>Şifreli arşivi indir</button>{" "}
      <button className="astral-pill" type="button" disabled={busy} onClick={download}>JSON dosyasını indir</button>{" "}
      <small>(şifrelenmemiş)</small>{" "}
      <button className="astral-pill" type="button" onClick={clear}>Dışa aktarımdan vazgeç</button>
    </div>}
    <p aria-live="polite" className="text-sm text-cyan-200">{notice}</p>
  </details><DeviceArchiveViewer available={available} getKey={getKey} onInvalidKey={onInvalidKey} /></>;
}
