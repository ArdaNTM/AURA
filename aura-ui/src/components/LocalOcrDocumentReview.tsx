import { useEffect, useRef, useState } from "react";
import { findLocalOcrText } from "../vision/localOcrFind";
import {
  MAX_OCR_SECTION_TEXT, prepareOcrDocument, type LocalOcrDocumentSection,
} from "../vision/localOcrDocument";

export default function LocalOcrDocumentReview({ sections, update }: {
  sections: readonly LocalOcrDocumentSection[];
  update: (sections: LocalOcrDocumentSection[]) => void;
}) {
  const [preview, setPreview] = useState<{ source: typeof sections; text: string } | null>(null);
  const [notice, setNotice] = useState("");
  const [query, setQuery] = useState("");
  const [found, setFound] = useState<{ source: typeof sections; result: ReturnType<typeof findLocalOcrText> } | null>(null);
  const [searchError, setSearchError] = useState("");
  useEffect(() => {
    const clear = () => {
      if (document.visibilityState === "visible") return;
      setQuery(""); setFound(null); setSearchError("");
    };
    document.addEventListener("visibilitychange", clear);
    return () => document.removeEventListener("visibilitychange", clear);
  }, []);
  const leases = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const urls = leases.current;
    return () => {
      for (const [url, timer] of urls) { clearTimeout(timer); URL.revokeObjectURL(url); }
      urls.clear();
    };
  }, []);

  function change(next: LocalOcrDocumentSection[]) {
    setPreview(null);
    setNotice("");
    setFound(null);
    setSearchError("");
    update(next);
  }

  function move(index: number, offset: -1 | 1) {
    const other = index + offset;
    if (other < 0 || other >= sections.length) return;
    const next = [...sections];
    [next[index], next[other]] = [next[other], next[index]];
    change(next);
  }

  function prepare() {
    if (document.visibilityState !== "visible") return;
    try {
      setPreview({ source: sections, text: prepareOcrDocument(sections) });
      setNotice("");
    } catch (error) {
      setPreview(null);
      setNotice(error instanceof Error ? error.message : "Belge önizlemesi hazırlanamadı.");
    }
  }

  function download() {
    if (!preview || preview.source !== sections || document.visibilityState !== "visible") return;
    if (prepareOcrDocument(sections) !== preview.text) return;
    const url = URL.createObjectURL(new Blob([preview.text], { type: "text/plain;charset=utf-8" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "aura-okunan-belge.txt";
    document.body.appendChild(anchor);
    try { anchor.click(); }
    finally {
      anchor.remove();
      leases.current.set(url, setTimeout(() => {
        URL.revokeObjectURL(url);
        leases.current.delete(url);
      }, 1000));
    }
    setPreview(null);
    setNotice("Metin dosyası tarayıcının indirme listesine gönderildi.");
  }

  return <section aria-label="Birleştirilmiş yerel belge" className="space-y-2 rounded border border-cyan-900 p-3">
    <h4 className="font-semibold">Belge metnini birleştir</h4>
    <p className="text-sm text-slate-400">
      Eklediğin bölümleri düzelt veya sırala. Yalnızca aşağıdaki metin, düz ve şifrelenmemiş bir dosya olarak indirilir.
      Kaynak görüntüler, sayfa bilgisi ve otomatik kayıt yoktur.
    </p>
    <form className="space-y-2" onSubmit={event => {
      event.preventDefault();
      if (document.visibilityState !== "visible") return;
      setFound(null); setSearchError("");
      try {
        setFound({ source: sections, result: findLocalOcrText(sections, query) });
      } catch (error) {
        setSearchError(error instanceof Error ? error.message : "Belgede arama yapılamadı.");
      }
    }}>
      <label className="grid gap-1">
        Okunan bölümlerde ara (yerel)
        <input value={query} minLength={2} maxLength={100} required
          className="rounded bg-slate-950 p-2"
          onChange={event => { setQuery(event.target.value); setFound(null); setSearchError(""); }} />
      </label>
      <button type="submit" className="astral-pill">İfadeyi bul</button>
    </form>
    {searchError && <p role="status">{searchError}</p>}
    {found?.source === sections && <section aria-label="Belge arama sonuçları">
      <p role="status">{found.result.total} eşleşme
        {found.result.total > found.result.hits.length ? " (ilk 32 gösteriliyor)" : ""}.</p>
      <ol className="space-y-2">{found.result.hits.map((hit, index) => <li key={index}>
        <p className="text-sm text-cyan-200">Bölüm {hit.section} · Sayfa {hit.page} · Satır {hit.line}</p>
        <p className="whitespace-pre-wrap break-words">{hit.before}<mark>{hit.match}</mark>{hit.after}</p>
      </li>)}</ol>
    </section>}
    <ol className="space-y-3">
      {sections.map((section, index) => <li key={section.id} className="space-y-1">
        <label className="grid gap-1">
          Bölüm {index + 1} · Sayfa {section.page}
          <textarea value={section.text} maxLength={MAX_OCR_SECTION_TEXT} rows={3}
            className="w-full rounded bg-slate-950 p-2"
            onChange={event => {
              const text = event.currentTarget.value;
              change(sections.map(item => item.id === section.id ? { ...item, text } : item));
            }} />
        </label>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="astral-pill" disabled={index === 0}
            aria-label={`Bölüm ${index + 1} yukarı`} onClick={() => move(index, -1)}>Yukarı</button>
          <button type="button" className="astral-pill" disabled={index === sections.length - 1}
            aria-label={`Bölüm ${index + 1} aşağı`} onClick={() => move(index, 1)}>Aşağı</button>
          <button type="button" className="astral-pill" aria-label={`Bölüm ${index + 1} kaldır`}
            onClick={() => change(sections.filter(item => item.id !== section.id))}>Kaldır</button>
        </div>
      </li>)}
    </ol>
    <button type="button" className="astral-pill" onClick={prepare}>Birleşik metni önizle</button>
    <button type="button" className="astral-pill ml-2" onClick={() => change([])}>Belge taslağını temizle</button>
    {preview?.source === sections && <div role="group" aria-label="İndirilecek birleşik metin" className="space-y-2">
      <pre className="max-h-56 overflow-y-auto whitespace-pre-wrap break-words">{preview.text}</pre>
      <button type="button" className="astral-pill" onClick={download}>Onayla ve TXT indir</button>
      <button type="button" className="astral-pill ml-2" onClick={() => setPreview(null)}>Önizlemeyi kapat</button>
    </div>}
    {notice && <p role="status" className="text-sm">{notice}</p>}
  </section>;
}
