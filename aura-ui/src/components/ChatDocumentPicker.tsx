import { useEffect, useRef, useState, type FormEvent } from "react";
import { analyzeChatDocument, type ChatDocumentResult } from "../documents/chatDocumentAnalysis";

export default function ChatDocumentPicker({ onResult }: { onResult: (result: ChatDocumentResult) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const operation = useRef<AbortController | null>(null);
  useEffect(() => () => operation.current?.abort(), []);

  function cancel() {
    operation.current?.abort();
    operation.current = null;
    setBusy(false);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!file || !query.trim() || operation.current) return;
    const controller = new AbortController();
    operation.current = controller;
    setError("");
    setBusy(true);
    try {
      const result = await analyzeChatDocument(file, query, controller.signal);
      if (operation.current === controller) onResult(result);
    } catch (reason) {
      if (!controller.signal.aborted) setError(reason instanceof Error ? reason.message : "Belge incelenemedi.");
    } finally {
      if (operation.current === controller) {
        setBusy(false);
        operation.current = null;
      }
    }
  }

  return (
    <details className="astral-card" aria-label="Sohbette belge inceleme">
      <summary>Sohbette belge incele</summary>
      <p>Seçtiğin dosya bu cihazda aranır. Metin modele, sunucuya veya internete gönderilmez.</p>
      <form className="space-y-2" onSubmit={submit}>
        <label className="block">Belge veya tablo seç
          <input type="file" accept=".txt,.md,.csv,.tsv,.docx,.xlsx,.pdf"
            onChange={event => { cancel(); setError(""); setFile(event.target.files?.[0] ?? null); }} />
        </label>
        <label className="block">Dosyada ne arayayım?
          <input value={query} maxLength={100} disabled={busy} onChange={event => setQuery(event.target.value)} />
        </label>
        <button type="submit" className="astral-pill" disabled={busy || !file || !query.trim()}>Kaynakları sohbete getir</button>
        {busy && <button type="button" className="astral-pill" onClick={cancel}>İptal</button>}
      </form>
      {error && <p role="alert">{error}</p>}
    </details>
  );
}
