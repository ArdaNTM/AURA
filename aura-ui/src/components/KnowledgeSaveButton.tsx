import { useEffect, useRef, useState } from "react";

export type KnowledgeCategory = "personal" | "research" | "document";
export const knowledgeApi = (import.meta.env.VITE_API_BASE_URL ?? "") + "/api/knowledge/local";

export default function KnowledgeSaveButton({ category, text, label = "Bilgi merkezine kaydet" }: {
  category: KnowledgeCategory; text: string; label?: string;
}) {
  const operation = useRef<AbortController | null>(null);
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => () => { operation.current?.abort(); operation.current = null; }, []);
  const tooLong = text.length > 8000;

  async function save() {
    if (operation.current || tooLong || !text.trim() ||
        !window.confirm("Gösterilen metin kişisel hafızana kaydedilsin mi? Başka bir yere gönderilmez.")) return;
    const controller = new AbortController();
    operation.current = controller;
    setBusy(true);
    setNotice("");
    try {
      const response = await fetch(knowledgeApi + "/records", {
        method: "POST", credentials: "same-origin", signal: controller.signal,
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ category, text, confirmed: true }),
      });
      if (operation.current !== controller) return;
      setNotice(response.ok ? "Yerel bilgi merkezine kaydedildi."
        : response.status === 403 ? "Hafıza yazma izni yok."
        : response.status === 503 ? "Yerel bilgi merkezi kullanılamıyor." : "Metin kaydedilemedi.");
    } catch {
      if (operation.current === controller) setNotice("Kayıt doğrulanamadı.");
    } finally {
      if (operation.current === controller) {
        operation.current = null;
        setBusy(false);
      }
    }
  }

  return <div className="space-y-1">
    <button className="astral-pill" type="button" disabled={busy || tooLong || !text.trim()}
      onClick={() => void save()}>{busy ? "Kaydediliyor…" : label}</button>
    {tooLong && <p className="text-xs">Kaydetmeden önce metni 8.000 karaktere kısalt.</p>}
    {notice && <p role="status" className="text-xs">{notice}</p>}
  </div>;
}
