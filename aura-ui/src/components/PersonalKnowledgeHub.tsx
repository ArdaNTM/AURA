import { useEffect, useRef, useState } from "react";
import KnowledgeSaveButton, { knowledgeApi, type KnowledgeCategory } from "./KnowledgeSaveButton";

type View = KnowledgeCategory | "tasks";
type Hit = { memory_id?: string; preview?: string; content?: string; content_truncated?: boolean; created_at: string };
const views: { id: View; title: string }[] = [
  { id: "personal", title: "Kişisel not" }, { id: "research", title: "Araştırma" },
  { id: "document", title: "Belge" }, { id: "tasks", title: "Görev geçmişi" },
];

export default function PersonalKnowledgeHub({ activeTaskId }: { activeTaskId?: string }) {
  const [view, setView] = useState<View>("personal");
  const [query, setQuery] = useState("");
  const [task, setTask] = useState("");
  const [draft, setDraft] = useState("");
  const [hits, setHits] = useState<Hit[] | null>(null);
  const [notice, setNotice] = useState("");
  const [bounded, setBounded] = useState(false);
  const [busy, setBusy] = useState(false);
  const pending = useRef<AbortController | null>(null);

  function clearSearch() {
    pending.current?.abort();
    pending.current = null;
    setBusy(false);
    setHits(null);
    setBounded(false);
    setNotice("");
  }
  useEffect(() => () => { pending.current?.abort(); pending.current = null; }, []);

  async function read() {
    if (pending.current) return;
    const id = task.trim();
    if (view === "tasks" && !id) return;
    const controller = new AbortController();
    pending.current = controller;
    setBusy(true);
    setHits(null);
    setBounded(false);
    setNotice("");
    try {
      const path = view === "tasks" ? `/tasks/${encodeURIComponent(id)}`
        : `/records?${new URLSearchParams({ category: view, query })}`;
      const response = await fetch(knowledgeApi + path, { credentials: "same-origin", signal: controller.signal, cache: "no-store" });
      if (pending.current !== controller) return;
      if (!response.ok) {
        setNotice(response.status === 403 ? "Bu hafıza okuması için açık izin gerekli." : "Yerel bilgi merkezi kullanılamıyor.");
        return;
      }
      const result = await response.json() as { hits: Hit[]; bounded?: boolean };
      if (pending.current === controller) {
        setHits(result.hits);
        setBounded(result.bounded === true);
      }
    } catch {
      if (pending.current === controller) setNotice("Hafıza sonucu alınamadı.");
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setBusy(false);
      }
    }
  }

  return <section aria-label="Kişisel bilgi merkezi" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Kişisel bilgi merkezi</h3>
    <p className="text-sm text-slate-400">Kendi görev geçmişini ve açıkça kaydettiğin metinleri yerel hafızada bul. Kayıtlar talimat olarak çalıştırılmaz.</p>
    <label className="block text-sm">Kayıt türü
      <select className="ml-2 bg-slate-900 p-1" value={view} onChange={event => {
        setView(event.target.value as View);
        clearSearch();
      }}>
        {views.map(item => <option key={item.id} value={item.id}>{item.title}</option>)}
      </select>
    </label>
    {view === "tasks" ? <>
      <label className="block text-sm">Görev kimliği
        <input className="ml-2 bg-slate-900 p-1" value={task} maxLength={128}
          onChange={event => { setTask(event.target.value); clearSearch(); }} />
      </label>
      {activeTaskId && <button className="astral-pill" type="button" onClick={() => {
        setTask(activeTaskId); clearSearch();
      }}>Son görevin kimliğini kullan</button>}
    </> : <label className="block text-sm">Aranacak metin
      <input className="ml-2 bg-slate-900 p-1" value={query} maxLength={200}
        onChange={event => { setQuery(event.target.value); clearSearch(); }} />
    </label>}
    <button className="astral-pill" type="button" disabled={busy || (view === "tasks" && !task.trim())}
      onClick={() => void read()}>{busy ? "Okunuyor…" : "Hafızada ara"}</button>
    {notice && <p role="alert" className="text-amber-300">{notice}</p>}
    {hits && <div>
      <p role="status">{hits.length ? `${hits.length} kayıt gösteriliyor.` : "Bu kapsamda kayıt bulunamadı."}</p>
      {bounded && <p className="text-sm">Arama sınırlı bir kayıt penceresini taradı. Daha dar bir arama yapabilirsin.</p>}
      <ul className="space-y-2">{hits.map((item, index) =>
        <li key={item.memory_id ?? index} className="whitespace-pre-wrap break-words border-t border-slate-800 pt-1">
          {item.preview ?? item.content}{item.content_truncated && "… (önizleme)"}
        </li>)}
      </ul>
    </div>}
    {view !== "tasks" && <details>
      <summary>Yeni metin kaydı</summary>
      <label className="block text-sm">Kaydedilecek metin
        <textarea value={draft} maxLength={8000} rows={4} className="block w-full bg-slate-900 p-2"
          onChange={event => setDraft(event.target.value)} />
      </label>
      <KnowledgeSaveButton key={view} category={view} text={draft} />
    </details>}
  </section>;
}
