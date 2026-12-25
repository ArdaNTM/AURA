import { useEffect, useRef, useState } from "react";
import { analyzeSelectedObjects } from "../api/client";

export default function SelectedFrameObjects({ readFrame }: { readFrame: () => string }) {
  const panel = useRef<HTMLDivElement>(null);
  const pending = useRef<AbortController | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");
  useEffect(() => {
    const stop = () => {
      pending.current?.abort();
      pending.current = null;
    };
    const reset = () => { stop(); setBusy(false); setMessage(""); };
    const hidden = () => panel.current?.closest("[hidden]") !== null;
    const onVisibility = () => { if (document.visibilityState !== "visible") reset(); };
    const observer = new MutationObserver(() => { if (hidden()) reset(); });
    for (let host = panel.current?.parentElement; host; host = host.parentElement) {
      observer.observe(host, { attributes: true, attributeFilter: ["hidden"] });
    }
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stop();
      observer.disconnect();
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, []);

  async function inspect() {
    if (!panel.current || panel.current.closest("[hidden]") || document.visibilityState !== "visible" || pending.current) return;
    const job = new AbortController();
    pending.current = job;
    setBusy(true);
    setMessage("");
    try {
      const result = await analyzeSelectedObjects(readFrame(), job.signal);
      if (pending.current !== job || job.signal.aborted) return;
      if (result.cloud_used !== false || result.safe_for_automated_input !== false || result.limited_categories !== true
          || !Array.isArray(result.objects) || result.objects.length > 16
          || result.objects.some(item => item.certainty !== "unverified" || typeof item.label !== "string")) {
        throw new Error("Yerel nesne sonucu doğrulanamadı.");
      }
      const labels = [...new Set(result.objects.map(item => item.label))];
      setMessage(labels.length ? "Modelin doğrulanmamış tahmini: " + labels.join(", ") + "."
        : "Model, desteklenen kategorilerde nesne öneremedi. Bu, karede nesne olmadığı anlamına gelmez.");
    } catch (error) {
      if (pending.current === job && !job.signal.aborted) {
        setMessage("Yerel nesne analizi kullanılamadı. AURA’daki model ve görüntü izni ayarlarını kontrol et.");
      }
    } finally {
      if (pending.current === job) { pending.current = null; setBusy(false); }
    }
  }

  return <div ref={panel} className="space-y-1">
    <button className="astral-pill" type="button" disabled={busy} onClick={() => void inspect()}>
      {busy ? "Nesneler yerelde inceleniyor…" : "Bu karedeki nesneleri yerelde tahmin et"}
    </button>
    <p className="text-xs">Tek kare, sınırlı nesne kategorileri. Kişi kimliği belirlenmez.</p>
    {message && <p role="status">{message}</p>}
  </div>;
}
