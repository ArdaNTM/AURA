import { useRef, useState } from "react";
import KnowledgeSaveButton from "./KnowledgeSaveButton";
import { exportChatResearch, type ResearchExportFormat, type ResearchSource } from "../api/client";

const OPTIONS: { format: ResearchExportFormat; label: string; filename: string }[] = [
  { format: "markdown", label: "Kaynaklı rapor (.md)", filename: "aura-arastirma.md" },
  { format: "csv", label: "Kaynak karşılaştırma tablosu (.csv)", filename: "aura-kaynak-karsilastirmasi.csv" },
  { format: "docx", label: "Word belgesi (.docx)", filename: "aura-arastirma.docx" },
  { format: "html", label: "Yazdırılabilir sunum (.html)", filename: "aura-sunum.html" },
];

export default function ChatResearchExport({ initialText, sources }: { initialText: string; sources: ResearchSource[] }) {
  const [edit, setEdit] = useState<string | null>(null);
  const [format, setFormat] = useState<ResearchExportFormat>("markdown");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");
  const lock = useRef(false);
  const text = edit ?? initialText;

  async function download() {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setFeedback("");
    try {
      const blob = await exportChatResearch(format, text, sources);
      const url = URL.createObjectURL(blob);
      try {
        const link = document.createElement("a");
        link.href = url;
        link.download = OPTIONS.find(item => item.format === format)?.filename ?? "aura-arastirma.md";
        link.click();
        setFeedback("Dosya hazırlandı.");
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch (reason) {
      setFeedback(reason instanceof Error ? reason.message : "Dosya hazırlanamadı.");
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }

  return (
    <details className="mt-3 space-y-2 rounded border border-cyan-900 p-2 text-xs">
      <summary>Düzenlenebilir araştırma raporu ve dışa aktarma</summary>
      <label className="block">Rapor metni
        <textarea rows={10} value={text} maxLength={18000} disabled={busy}
          onChange={event => setEdit(event.target.value)} className="mt-1 block w-full resize-y rounded bg-slate-950 p-2" />
      </label>
      <p>Kaynaklar eklenir ve doğrulanmamış olarak işaretlenir.</p>
      <label>Dosya türü
        <select value={format} disabled={busy} onChange={event => setFormat(event.target.value as ResearchExportFormat)}>
          {OPTIONS.map(item => <option key={item.format} value={item.format}>{item.label}</option>)}
        </select>
      </label>
      <button type="button" className="astral-pill" disabled={busy} onClick={() => void download()}>Dosyayı indir</button>
      <KnowledgeSaveButton category="research" text={text} label="Rapor metnini bilgi merkezine kaydet" />
      <p role="status">{feedback}</p>
    </details>
  );
}
