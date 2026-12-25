import { useEffect, useMemo, useRef, useState } from "react";
import KnowledgeSaveButton from "./KnowledgeSaveButton";
import {
  findLocalLines, type LocalSearchMode, type LocalTextPreview,
} from "../documents/localTextPreview";
import {
  findLocalTableRows, MAX_TABLE_ROWS, previewLocalTable, supportsLocalTable, type LocalTable,
} from "../documents/localTablePreview";

import {
  addLocalSource, compareLocalSources, MAX_COMPARISON_SOURCES, MAX_MATCHES_PER_SOURCE, removeLocalSource, type LocalSource,
} from "../documents/localDocumentComparison";

import { findLocalCells, localCellExcerpt, type LocalSheet } from "../documents/localXlsx";
import { readLocalDocument, readLocalDocumentBatch } from "../documents/readLocalDocument";
import { cleanLocalDisplay } from "../documents/localTextPreview";
import { localCitationReport } from "../documents/localCitationReport";
import { buildRankedIndex, MAX_RANKED_HITS, searchRankedIndex } from "../documents/localRankedRetrieval";
const isDocx = (name: string) => /\.docx$/i.test(name);

function WorkbookPreview({ sheets, query }: { sheets: LocalSheet[]; query: string }) {
  const [selected, setSelected] = useState(0);
  const sheet = sheets[selected];
  if (!sheet) return null;
  const cells = findLocalCells(sheet, query);
  return <section aria-label="Yerel Excel önizleme" className="space-y-2">
    <label className="block text-sm">Sayfa
      <select className="ml-2 max-w-full" value={selected} onChange={event => setSelected(Number(event.currentTarget.value))}>
        {sheets.map((item, index) => <option key={index} value={index}>{item.label}</option>)}
      </select>
    </label>
    <p role="status" className="text-xs text-slate-400">
      {cells.length ? cells.length + " hücre gösteriliyor (en fazla 40)." : "Eşleşme bulunamadı."}
      {sheet.limited && " Arama ilk 2400 hücre kaydıyla sınırlı."}
      {" "}Biçimlendirme uygulanmaz; formüller ve dış bağlantılar çalıştırılmaz.
    </p>
    <table className="w-full text-xs">
      <caption className="sr-only">Hücre adresleriyle ham Excel değerleri</caption>
      <thead><tr><th scope="col" className="p-2 text-left">Hücre</th><th scope="col" className="p-2 text-left">Değer</th></tr></thead>
      <tbody>{cells.map(cell => <tr key={cell.ref} className="border-t border-cyan-950">
        <th scope="row" className="p-2 text-left align-top text-cyan-300">{cell.ref}</th>
        <td className="whitespace-pre-wrap break-words p-2">
          {cell.formula ? "Formül (hesaplanmadı)" : localCellExcerpt(cell, query)}
        </td>
      </tr>)}</tbody>
    </table>
  </section>;
}

function TableRows({ table, query }: { table: LocalTable; query: string }) {
  const rows = findLocalTableRows(table, query);
  return <>
    <p role="status" className="text-xs text-slate-400">
      {rows.length ? 'En fazla 40 kayıt gösterilir: ' + rows.length + '.' : "Eşleşme bulunamadı."}
      {table.rowLimitReached && ' Arama ilk ' + MAX_TABLE_ROWS + ' kayıtla sınırlı.'}
      {" "}Kaynak satırları dosyadaki konumu gösterir. Hücreler düz metindir, formüller çalıştırılmaz.
    </p>
    {rows.length > 0 && <div className="overflow-x-auto">
      <table className="w-full text-xs">
        <caption className="sr-only">Kaynak satırı ve sütun numaralarıyla yerel tablo</caption>
        <thead><tr>
          <th scope="col" className="p-2 text-left">Kaynak satırı</th>
          {Array.from({ length: table.columns }, (_, i) =>
            <th key={i} scope="col" className="min-w-24 p-2 text-left">Sütun {i + 1}</th>)}
        </tr></thead>
        <tbody>{rows.map(row =>
          <tr key={row.startLine} className="border-t border-cyan-950">
            <th scope="row" className="p-2 text-left align-top text-cyan-300">
              {row.startLine === row.endLine ? row.startLine : row.startLine + "–" + row.endLine}
            </th>
            {Array.from({ length: table.columns }, (_, i) => {
              const cell = row.cells[i];
              const value = cell ? (cell.leading ? "… " : "") + cell.text + (cell.trailing ? " …" : "") : "";
              return <td key={i} className="max-w-64 whitespace-pre-wrap break-words p-2 align-top">
                {cell?.matched ? <mark>{value}</mark> : value}
              </td>;
            })}
          </tr>)}</tbody>
      </table>
    </div>}
  </>;
}

export default function LocalDocumentPreview() {
  const generation = useRef(0);
  const singleAbort = useRef<AbortController | null>(null);
  const batchAbort = useRef<AbortController | null>(null);
  const sourceId = useRef(0);
  const [batchFiles, setBatchFiles] = useState<File[]>([]);
  const [batchWorking, setBatchWorking] = useState(false);
  const [batchResult, setBatchResult] = useState<{ added: number; skipped: { position: number; name: string; explanation: string }[] } | null>(null);
  const [pdfInfo, setPdfInfo] = useState<{total: number; read: number; shortened: boolean} | null>(null);
  const [activeSource, setActiveSource] = useState<LocalSource | null>(null);
  const [sources, setSources] = useState<readonly LocalSource[]>([]);
  const [compareMode, setCompareMode] = useState<"phrase" | "ranked">("phrase");
  const [compareQuery, setCompareQuery] = useState("");
  const [compareSourceId, setCompareSourceId] = useState<number | null>(null);
  const [includeExcerpts, setIncludeExcerpts] = useState(false);
  const [compareError, setCompareError] = useState("");
  const [workbook, setWorkbook] = useState<LocalSheet[] | null>(null);
  const [table, setTable] = useState<LocalTable | null>(null);
  const [tableError, setTableError] = useState("");
  const [view, setView] = useState<"table" | "lines">("lines");
  const [picked, setPicked] = useState<File | null>(null);
  const [preview, setPreview] = useState<LocalTextPreview | null>(null);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState<LocalSearchMode>("phrase");
  const [error, setError] = useState("");
  const [working, setWorking] = useState(false);
  useEffect(() => () => { generation.current++; singleAbort.current?.abort(); batchAbort.current?.abort(); batchAbort.current = null; }, []);

  function reset(file: File | null = null) {
    generation.current++;
    singleAbort.current?.abort();
    singleAbort.current = null;
    setPdfInfo(null);
    setPicked(file);
    setPreview(null);
    setActiveSource(null);
    setWorkbook(null);
    setTable(null);
    setTableError("");
    setView("lines");
    setQuery("");
    setMode("phrase");
    setError("");
    setWorking(false);
  }

  async function showPicked() {
    if (!picked || singleAbort.current) return;
    const token = ++generation.current;
    const controller = new AbortController();
    singleAbort.current = controller;
    setWorking(true);
    setError("");
    try {
      const result = await readLocalDocument(picked, ++sourceId.current, controller.signal);
      if (token !== generation.current) return;
      const { bytes } = result;
      if (supportsLocalTable(picked.name)) {
        try {
          setTable(previewLocalTable(picked.name, bytes));
          setView("table");
        } catch (reason) {
          setTableError(reason instanceof Error ? reason.message : "Tablo okunamadı.");
        }
      }
      if (token === generation.current) {
        setPreview(result.preview);
        setWorkbook(result.book);
        setPdfInfo(result.pdfInfo);
        setActiveSource(result.source);
        setPicked(null);
      }
    } catch (reason) {
      if (token === generation.current) setError(reason instanceof Error ? reason.message : "Dosya okunamadı.");
    } finally {
      if (token === generation.current) { setWorking(false); singleAbort.current = null; }
    }
  }

  function cancelBatch() {
    batchAbort.current?.abort();
    batchAbort.current = null;
    setBatchWorking(false);
    setBatchFiles([]);
    setBatchResult(null);
  }

  async function addSelectedBatch() {
    if (!batchFiles.length || batchAbort.current) return;
    const controller = new AbortController();
    batchAbort.current = controller;
    setBatchWorking(true);
    setBatchResult(null);
    setCompareError("");
    try {
      const { sources: next, added, skipped } = await readLocalDocumentBatch(
        batchFiles, sources, () => ++sourceId.current, controller.signal,
      );
      if (batchAbort.current !== controller) return;
      setSources(next);
      setIncludeExcerpts(false);
      setBatchResult({ added, skipped });
      setBatchFiles([]);
    } catch (reason) {
      if (batchAbort.current === controller) {
        setCompareError(reason instanceof Error ? reason.message : "Belgeler eklenemedi.");
      }
    } finally {
      if (batchAbort.current === controller) { batchAbort.current = null; setBatchWorking(false); }
    }
  }

  function addToComparison() {
    if (!activeSource || batchAbort.current) return;
    try {
      setSources(addLocalSource(sources, activeSource));
      setIncludeExcerpts(false);
      setCompareError("");
    } catch (reason) {
      setCompareError(reason instanceof Error ? reason.message : "Belge eklenemedi.");
    }
  }

  const scopedSources = useMemo(() => compareSourceId === null ? sources
    : sources.filter(source => source.id === compareSourceId), [sources, compareSourceId]);
  const comparisons = useMemo(() => compareMode === "phrase" ? compareLocalSources(scopedSources, compareQuery) : [],
    [scopedSources, compareQuery, compareMode]);
  const rankedIndex = useMemo(() => compareMode === "ranked" && scopedSources.length > 0 ? buildRankedIndex(scopedSources) : null,
    [scopedSources, compareMode]);
  const ranked = useMemo(() => rankedIndex ? searchRankedIndex(rankedIndex, compareQuery) : [], [rankedIndex, compareQuery]);
  const citations = compareMode === "ranked" ? ranked : comparisons.flatMap(source => source.lines.map(line => ({
    sourceId: source.id, name: source.name, citation: line.citation, text: line.text,
    leading: line.startsMidLine, trailing: line.shortened,
  })));

  function downloadCitations() {
    if (!citations.length) return;
    try {
      const partial = rankedIndex?.limited ?? comparisons.some(source => source.limited);
      const data = localCitationReport(compareMode, partial, citations, includeExcerpts);
      const url = URL.createObjectURL(new Blob([data], { type: "application/json" }));
      try {
        const link = document.createElement("a");
        link.href = url;
        link.download = "aura-belge-kaynaklari.json";
        link.click();
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      setCompareError("");
    } catch {
      setCompareError("Kaynak raporu indirilemedi.");
    }
  }

  const activeCompared = activeSource && sources.some(source => source.id === activeSource.id);
  const numbering = pdfInfo ? "sayfa" : preview && isDocx(preview.name) ? "paragraf" : "satır";
  const showTable = view === "table" && table !== null;
  const lines = preview && !showTable ? findLocalLines(preview, query, mode) : [];
  return <section aria-label="Yerel belge önizleme" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Yerel belge önizleme</h3>
    <p className="text-sm text-slate-400">UTF-8 metin, standart Word DOCX paragrafları Excel XLSX hücreleri veya PDF metnini önizle. İçerik sunucuya, modele veya hafızaya gönderilmez.</p>
    <label className="block text-sm">
      Dosya seç (TXT, Markdown, CSV, TSV: 256 KB; DOCX, XLSX, PDF: 4 MB)
      <input type="file" accept=".txt,.md,.markdown,.csv,.tsv,.docx,.xlsx,.pdf" className="mt-2 block max-w-full"
        onChange={event => {
          const selected = event.currentTarget.files?.[0];
          event.currentTarget.value = "";
          if (selected) reset(selected);
        }} />
    </label>
    {picked && <button type="button" className="astral-pill" disabled={working}
      onClick={() => void showPicked()}>{working ? "Yerelde okunuyor…" : "Seçtiğim dosyayı yerelde aç"}</button>}
    {(picked || preview) && <button type="button" className="astral-pill" onClick={() => reset()}>
      Açık belgeyi kapat
    </button>}
    {error && <p role="alert" className="text-amber-300">{error}</p>}
    {preview && <div className="space-y-3">
      <h4 className="break-all text-cyan-200">{preview.name}</h4>
      {pdfInfo && <p className="text-xs text-slate-400">
        {pdfInfo.read}/{pdfInfo.total} sayfa incelendi. Yalnızca seçilebilir metin gösterilir, OCR yapılmaz.
        {pdfInfo.shortened && " Uzun sayfaların metni kısaltıldı."}
      </p>}
      {activeSource && <button type="button" className="astral-pill" disabled={!!activeCompared || batchWorking} onClick={addToComparison}>
        {activeCompared ? "Karşılaştırmaya eklendi" : "Açık belgeyi karşılaştırmaya ekle"}
      </button>}
      {table && <label className="block text-sm">
        Görünüm
        <select value={view} className="ml-2 rounded border border-cyan-900 p-1"
          onChange={event => setView(event.currentTarget.value === "table" ? "table" : "lines")}>
          <option value="table">Tablo</option>
          <option value="lines">Kaynak satırları</option>
        </select>
      </label>}
      {tableError && <p role="status" className="text-amber-300">{tableError} Kaynak satırları gösteriliyor.</p>}
      <label className="block text-sm">
        Önizlemede ara
        <input type="search" value={query} maxLength={100}
          className="mt-2 block w-full rounded border border-cyan-900 p-2"
          onChange={event => setQuery(event.currentTarget.value)} />
      </label>
      {workbook ? <WorkbookPreview sheets={workbook} query={query} /> : showTable && table ? <TableRows table={table} query={query} /> : <>
      <label className="block text-sm">
        Arama biçimi
        <select value={mode} className="ml-2 rounded border border-cyan-900 p-1"
          onChange={event => setMode(event.currentTarget.value === "allWords" ? "allWords" : "phrase")}>
          <option value="phrase">Tam ifade</option>
          <option value="allWords">Tüm sözcükler aynı {numbering} içinde</option>
        </select>
      </label>
      <p role="status" className="text-xs text-slate-400">
        {lines.length ? `${lines.length} ${numbering} gösteriliyor (en fazla 40).` : "Eşleşme bulunamadı."}
        {preview.lineLimitReached && (" Arama ilk 1200 " + numbering + " ile sınırlı.")}
        {" "}Uzun bölümlerde en fazla 700 karakter gösterilir. Arama bölümün tamamını tarar.
      </p>
      <ol aria-label="Belge kaynak satırları" className="space-y-1">
        {lines.map(line => (
          <li key={line.number} className="grid grid-cols-[3rem_minmax(0,1fr)] items-start gap-2 rounded border border-cyan-950 p-2">
            <span className="text-xs text-cyan-300" aria-label={numbering + " " + line.number}>{line.number}</span>
            <pre className="whitespace-pre-wrap break-words text-xs text-slate-200">{line.startsMidLine ? "… " : ""}{line.text}{line.shortened ? " …" : ""}</pre>
          </li>
        ))}
      </ol>
      </>}
    </div>}
    <div className="space-y-2 border-t border-cyan-900 pt-3">
      <label className="block text-sm">Aramaya birden çok belge seç
        <input type="file" multiple accept=".txt,.md,.markdown,.csv,.tsv,.docx,.xlsx,.pdf"
          disabled={batchWorking || sources.length === MAX_COMPARISON_SOURCES}
          className="mt-2 block max-w-full" onChange={event => {
            const files = event.currentTarget.files;
            const count = files?.length ?? 0;
            setBatchResult(null);
            if (count + sources.length > MAX_COMPARISON_SOURCES) {
              setBatchFiles([]);
              setCompareError("Toplamda en fazla 4 belge eklenebilir.");
            } else {
              setBatchFiles(Array.from(files ?? []));
              setCompareError("");
            }
            event.currentTarget.value = "";
          }} />
      </label>
      {batchFiles.length > 0 && <>
        <ol className="list-decimal pl-5 text-xs">
          {batchFiles.map((file, i) => <li key={i} className="break-all">{cleanLocalDisplay(file.name).slice(0, 100)}</li>)}
        </ol>
        <button type="button" className="astral-pill"
          disabled={batchWorking || batchFiles.length + sources.length > MAX_COMPARISON_SOURCES}
          onClick={() => void addSelectedBatch()}>{batchWorking ? "Belgeler yerelde okunuyor…" : "Seçili belgeleri yerel aramaya ekle"}</button>
        <button type="button" className="astral-pill" onClick={cancelBatch}>{batchWorking ? "Okumayı iptal et" : "Seçimi temizle"}</button>
      </>}
      {batchResult && <div role="status" className="text-xs text-slate-400">
        {batchResult.added} belge eklendi. {batchResult.skipped.length} belge atlandı.
        <ul>{batchResult.skipped.map(item => <li key={item.position} className="break-all">{item.name}: {item.explanation}</li>)}</ul>
      </div>}
    </div>
    {compareError && <p role="alert" className="text-amber-300">{compareError}</p>}
    {sources.length > 0 && <section aria-label="Yerel belge karşılaştırma" className="space-y-3 border-t border-cyan-900 pt-3">
      <h4 className="font-semibold text-cyan-100">Belgelerde karşılaştırmalı arama</h4>
      <p className="text-xs text-slate-400">
        {sources.length}/{MAX_COMPARISON_SOURCES} belge. Yalnızca eklediğin belgeler bu panel açıkken karşılaştırılır.
        Metin satırı, Word paragrafı, Excel hücresi ve PDF sayfası kaynak olarak gösterilir. Sonuçlar sunucuya, modele veya kalıcı hafızaya gönderilmez.
      </p>
      <ul className="space-y-1">
        {sources.map(source => <li key={source.id} className="flex items-start justify-between gap-2">
          <span className="min-w-0 break-all text-sm">Kaynak #{source.id}: {source.preview.name}</span>
          <button type="button" className="astral-pill" disabled={batchWorking} aria-label={"Kaynak " + source.id + " karşılaştırmadan çıkar"}
            onClick={() => {
              if (batchAbort.current) return;
              setSources(removeLocalSource(sources, source.id));
              setCompareError("");
              if (compareSourceId === source.id) setCompareSourceId(null);
              setIncludeExcerpts(false);
              if (sources.length === 1) setCompareQuery("");
            }}>Çıkar</button>
        </li>)}
      </ul>
      <button type="button" className="astral-pill" disabled={batchWorking} onClick={() => {
        if (batchAbort.current) return;
        setSources([]);
        setBatchResult(null);
        setCompareMode("phrase");
        setCompareSourceId(null);
        setIncludeExcerpts(false);
        setCompareQuery("");
        setCompareError("");
      }}>Karşılaştırmayı temizle</button>
      {sources.length > 0 && <>
        <label className="block text-sm">
          Ekli belgelerde ara
          <input type="search" value={compareQuery} maxLength={100}
            className="mt-2 block w-full rounded border border-cyan-900 p-2"
            onChange={event => { setCompareQuery(event.currentTarget.value); setIncludeExcerpts(false); }} />
        </label>
        <label className="block text-sm">Arama biçimi
          <select value={compareMode} className="ml-2 rounded border border-cyan-900 p-1"
            onChange={event => {
              setCompareMode(event.currentTarget.value === "ranked" ? "ranked" : "phrase");
              setIncludeExcerpts(false);
            }}>
            <option value="phrase">Tam ifade</option>
            <option value="ranked">Sözcük eşleşmesine göre sırala</option>
          </select>
        </label>
        <label className="block text-sm">Aranacak kaynak
          <select value={compareSourceId ?? ""} className="ml-2 max-w-full rounded border border-cyan-900 p-1"
            onChange={event => {
              setCompareSourceId(event.currentTarget.value === "" ? null : Number(event.currentTarget.value));
              setIncludeExcerpts(false);
            }}>
            <option value="">Tüm ekli belgeler</option>
            {sources.map(source => <option key={source.id} value={source.id}>
              Kaynak #{source.id}: {source.preview.name}
            </option>)}
          </select>
        </label>
        {citations.length > 0 && <div className="space-y-2">
          <label className="block text-xs">
            <input type="checkbox" className="mr-2" checked={includeExcerpts}
              onChange={event => setIncludeExcerpts(event.currentTarget.checked)} />
            Görünen metin alıntılarını da rapora ekle
          </label>
          <p className="text-xs text-slate-400">Rapor kaynak adlarını içerir. Alıntıları eklersen belge metni de dosyaya yazılır.</p>
          <button type="button" className="astral-pill" onClick={downloadCitations}>Görünen kaynakları JSON olarak indir</button>
          <KnowledgeSaveButton category="document" label="Belge kaynak raporunu bilgi merkezine kaydet"
            text={localCitationReport(compareMode, rankedIndex?.limited ?? comparisons.some(source => source.limited), citations, includeExcerpts)} />
        </div>}
        {rankedIndex && <>
          <p role="status" className="text-xs text-slate-400">
            {compareQuery.trim() && (ranked.length ? ranked.length + " sonuç (en fazla " + MAX_RANKED_HITS + "). " : "Eşleşme bulunamadı. ")}
            {rankedIndex.limited && "Uzun belgelerin yalnızca bir bölümü dizine alındı. "}
            Sonuçlar yerel sözcük eşleşmesine göre sıralanır; anlam benzerliği hesaplanmaz.
          </p>
          <ol className="space-y-2">{ranked.map(hit => <li key={hit.sourceId + ":" + hit.number}
            className="rounded border border-cyan-950 p-2">
            <span className="break-all text-xs text-cyan-300">Kaynak #{hit.sourceId}: {hit.name}, {hit.citation}</span>
            <pre className="whitespace-pre-wrap break-words text-xs">{hit.leading ? "… " : ""}{hit.text}{hit.trailing ? " …" : ""}</pre>
          </li>)}</ol>
        </>}
        {comparisons.length > 0 && <p className="text-xs text-slate-400">
          Belge başına ilk {MAX_MATCHES_PER_SOURCE} eşleşme gösterilir.
        </p>}
        {comparisons.map(source => <div key={source.id} className="rounded border border-cyan-950 p-2">
          <h5 className="break-all text-sm text-cyan-200">Kaynak #{source.id}: {source.name}</h5>
          {source.limited && <p className="text-xs text-slate-400">Belgenin yalnızca bir bölümü dizine alındı.</p>}
          {source.lines.length === 0 ? <p className="text-xs text-slate-400">Eşleşme bulunamadı.</p> :
            <ol className="space-y-1">{source.lines.map(line => <li key={line.number}>
              <span className="text-xs text-cyan-300">{line.citation}</span>
              <pre className="whitespace-pre-wrap break-words text-xs">{line.startsMidLine ? "… " : ""}{line.text}{line.shortened ? " …" : ""}</pre>
            </li>)}</ol>}
        </div>)}
      </>}
    </section>}
  </section>;
}
