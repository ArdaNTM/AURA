import { useEffect, useRef, useState } from "react";
import { checkOcrHandoff } from "../vision/checkOcrHandoff";

export default function LocalOcrHandoffCheck() {
  const note = useRef<HTMLInputElement>(null);
  const png = useRef<HTMLInputElement>(null);
  const sequence = useRef(0);
  const [result, setResult] = useState("");
  useEffect(() => {
    const clear = () => {
      if (document.visibilityState === "visible") return;
      sequence.current++;
      if (note.current) note.current.value = "";
      if (png.current) png.current.value = "";
      setResult("");
    };
    document.addEventListener("visibilitychange", clear);
    return () => { sequence.current++; document.removeEventListener("visibilitychange", clear); };
  }, []);
  const changed = () => { sequence.current++; setResult(""); };
  return <details className="space-y-2">
    <summary>OCR notunu PNG ile karşılaştır</summary>
    <p>Dosyalar yalnızca bu tarayıcıda karşılaştırılır. Eşleşme metnin doğruluğunu veya notun kimden geldiğini kanıtlamaz.</p>
    <label className="block">OCR notu (JSON) <input ref={note} type="file" accept=".json,application/json" onChange={changed} /></label>
    <label className="block">Önizleme (PNG) <input ref={png} type="file" accept=".png,image/png" onChange={changed} /></label>
    <button type="button" className="astral-pill" onClick={async event => {
      if (!event.nativeEvent.isTrusted || document.visibilityState !== "visible") return;
      const first = note.current?.files?.[0], second = png.current?.files?.[0];
      const id = ++sequence.current;
      if (!first || !second) { setResult("İki dosyayı da seç."); return; }
      setResult("Yerelde karşılaştırılıyor…");
      try {
        const match = await checkOcrHandoff(first, second);
        if (sequence.current === id && document.visibilityState === "visible")
          setResult(match ? "PNG boyutları ve SHA-256 özeti notla eşleşiyor." : "PNG bu nottaki boyut veya özetle eşleşmiyor.");
      } catch {
        if (sequence.current === id && document.visibilityState === "visible") setResult("Dosyalar doğrulanamadı.");
      }
    }}>Yalnızca yerelde karşılaştır</button>
    {result && <p role="status">{result}</p>}
  </details>;
}
