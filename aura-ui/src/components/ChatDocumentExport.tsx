import { useState } from "react";
import type { ChatDocumentResult } from "../documents/chatDocumentAnalysis";

export default function ChatDocumentExport({ documentResult }: { documentResult: ChatDocumentResult }) {
  const [error, setError] = useState("");
  function exportCopy() {
    try {
      // Only already displayed excerpts are included. No source path, no
      // external API call, and no write access to the original document.
      const copy = documentResult.findings.map(item => item.citation + "\n" + item.excerpt).join("\n\n");
      const url = URL.createObjectURL(new Blob([copy], { type: "text/plain;charset=utf-8" }));
      try {
        const link = document.createElement("a");
        link.href = url;
        link.download = "aura-belge-alintilari.txt";
        link.click();
      } finally {
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      setError("");
    } catch {
      setError("Alıntılar dosyası hazırlanamadı.");
    }
  }
  return <>
    <button type="button" className="astral-pill" onClick={exportCopy}>Bu alıntıları yeni TXT dosyası olarak indir</button>
    {error && <p role="alert">{error}</p>}
  </>;
}
