import { useEffect, useRef, useState } from "react";
import { MAX_OCR_EVIDENCE_LINES, prepareOcrEvidenceNote, type LocalOcrSource } from "../vision/localOcrEvidence";
import type { OcrPreviewLine } from "../vision/localOcrLines";

export default function LocalOcrEvidenceExport({ source, lines, highlighted, onHighlight }: {
  source: LocalOcrSource | null;
  lines: OcrPreviewLine[];
  highlighted: number | null;
  onHighlight: (value: number | null) => void;
}) {
  const [picked, setPicked] = useState<number[]>([]);
  const [prepared, setPrepared] = useState("");
  const [notice, setNotice] = useState("");
  const leases = useRef(new Map<string, ReturnType<typeof setTimeout>>());
  useEffect(() => {
    const urls = leases.current;
    return () => {
      for (const [url, timer] of urls) { clearTimeout(timer); URL.revokeObjectURL(url); }
      urls.clear();
    };
  }, []);

  function toggle(index: number, isChecked: boolean) {
    setPicked(previous => isChecked
      ? previous.length < MAX_OCR_EVIDENCE_LINES ? [...previous, index] : previous
      : previous.filter(item => item !== index));
    setPrepared("");
    setNotice("");
  }

  function prepare() {
    if (!source || document.visibilityState !== "visible") return;
    try {
      setPrepared(prepareOcrEvidenceNote(source, lines, picked));
      setNotice("");
    } catch (error) {
      setPrepared("");
      setNotice(error instanceof Error ? error.message : "OCR notu hazırlanamadı.");
    }
  }

  function download() {
    if (!source || !prepared || document.visibilityState !== "visible") return;
    // A prepared note is usable only with the still-visible exact selection.
    if (prepared !== prepareOcrEvidenceNote(source, lines, picked)) return;
    const url = URL.createObjectURL(new Blob([prepared], { type: "application/json" }));
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "aura-yerel-ocr-notu.json";
    document.body.appendChild(anchor);
    try { anchor.click(); }
    finally {
      anchor.remove();
      leases.current.set(url, setTimeout(() => {
        URL.revokeObjectURL(url);
        leases.current.delete(url);
      }, 1000));
    }
    setPrepared("");
    setNotice("İndirme tarayıcıya iletildi.");
  }

  return <section className="space-y-2" aria-label="Yerel OCR notu">
    <ol aria-label="Önizlemede bulunan satırlar" className="max-h-60 space-y-1 overflow-y-auto">
      {lines.map((line, index) => <li key={index} className="flex items-start gap-2">
        {source && <input type="checkbox" className="mt-2"
          aria-label={`Satır ${index + 1}: nota ekle`} checked={picked.includes(index)}
          disabled={picked.length >= MAX_OCR_EVIDENCE_LINES && !picked.includes(index)}
          onChange={event => toggle(index, event.currentTarget.checked)} />}
        <button type="button" aria-pressed={highlighted === index}
          className="astral-pill max-w-full whitespace-normal break-words text-start"
          onClick={() => onHighlight(highlighted === index ? null : index)}>
          {index + 1}. {line.text}
        </button>
      </li>)}
    </ol>
    {source && <>
      <p className="text-xs text-slate-400">
        Notta yalnızca seçtiğin metin satırları, kırpım boyutu ve doğrulama özeti bulunur; görüntü eklenmez.
        Dosya şifrelenmez ve AURA dosyayı hiçbir yere göndermez.
      </p>
      <button type="button" className="astral-pill" disabled={!picked.length} onClick={prepare}>Seçili satırları önizle</button>
    </>}
    {prepared && <div role="group" aria-label="İndirilecek OCR notu" className="space-y-2">
      <pre className="max-h-56 overflow-y-auto whitespace-pre-wrap break-words">{prepared}</pre>
      <button type="button" className="astral-pill" onClick={download}>OCR notunu JSON olarak indir</button>{" "}
      <button type="button" className="astral-pill" onClick={() => setPrepared("")}>Önizlemeyi kapat</button>
    </div>}
    {notice && <p role="status" className="text-xs text-cyan-100">{notice}</p>}
  </section>;
}
