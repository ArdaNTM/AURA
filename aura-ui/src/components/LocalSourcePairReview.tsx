import { useEffect, useRef, useState } from "react";
import { displaySourceText, inspectSourcePair, MAX_SOURCE_PAIR_BYTES, validSourcePairPin } from "../developer/localSourcePair";

export default function LocalSourcePairReview() {
  const [file, setFile] = useState<File | null>(null);
  const [pin, setPin] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [pair, setPair] = useState<Awaited<ReturnType<typeof inspectSourcePair>> | null>(null);
  const [full, setFull] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const epoch = useRef(0);

  function invalidate() {
    epoch.current++;
    setBusy(false); setPair(null); setFull(false); setError("");
  }
  useEffect(() => {
    const clearWhenHidden = () => {
      if (document.visibilityState !== "hidden") return;
      invalidate(); setFile(null); setPin("");
      if (input.current) input.current.value = "";
    };
    document.addEventListener("visibilitychange", clearWhenHidden);
    return () => { epoch.current++; document.removeEventListener("visibilitychange", clearWhenHidden); };
  }, []);

  const canOpen = !!(file && file.size > 0 && file.size <= MAX_SOURCE_PAIR_BYTES && validSourcePairPin(pin) && !busy);
  async function openPair() {
    if (!file || !canOpen || document.visibilityState !== "visible") return;
    const run = ++epoch.current;
    setBusy(true); setError(""); setPair(null); setFull(false);
    try {
      const result = await inspectSourcePair(new Uint8Array(await file.arrayBuffer()), pin);
      if (run === epoch.current) setPair(result);
    } catch (reason) {
      if (run === epoch.current) setError(reason instanceof Error ? reason.message : "Kaynak çifti okunamadı.");
    } finally {
      if (run === epoch.current) setBusy(false);
    }
  }

  return <section aria-label="Yerel kaynak çifti incelemesi" className="space-y-2 rounded border border-cyan-900 p-3">
    <h4 className="font-semibold text-cyan-100">Hazırlanan kaynağı yan yana incele</h4>
    <p className="text-sm">Hazırlama aracının ürettiği kaynak çifti JSON dosyasını ve güvenilir kanaldan ayrı aldığın dosya SHA-256 değerini seç.
      Görünmez denetim karakterleri U+ koduyla gösterilir. Burada hiçbir kod çalıştırılmaz, değişiklik uygulanmaz veya veri gönderilmez. Özet eşleşmesi kimlik ya da onay kanıtı değildir.</p>
    <label className="block">Kaynak çifti JSON <input ref={input} type="file" accept=".json,application/json"
      onChange={event => {
        invalidate();
        const next = event.currentTarget.files?.[0] ?? null;
        setFile(next);
        if (next && (!next.size || next.size > MAX_SOURCE_PAIR_BYTES)) setError("512 KiB veya daha küçük bir JSON seç.");
      }} /></label>
    <label className="block">Beklenen dosya SHA-256 <input className="max-w-full border" type="text" maxLength={64}
      spellCheck={false} autoComplete="off" value={pin} onChange={event => { invalidate(); setPin(event.currentTarget.value); }} /></label>
    <div className="flex flex-wrap gap-2">
      <button className="astral-pill" type="button" disabled={!canOpen}
        onClick={event => { if (event.nativeEvent.isTrusted) void openPair(); }}>Özeti doğrula ve karşılaştır</button>
      {file && <button className="astral-pill" type="button" onClick={() => {
        invalidate(); setPin(""); setFile(null);
        if (input.current) input.current.value = "";
      }}>Kaynak çiftini temizle</button>}
    </div>
    {busy && <p role="status">Kaynak özeti doğrulanıyor…</p>}
    {error && <p role="alert">{error}</p>}
    {pair && <div className="space-y-2">
      <p role="status">Dosya ve iki kaynak özeti eşleşti: <bdi>{displaySourceText(pair.target)}</bdi></p>
      <details className="break-all"><summary>Hazırlama kimlikleri</summary>
        <p>Temel: {pair.base}</p><p>Ağaç: {pair.tree}</p><p>Taslak: {pair.draft}</p><p>Yama: {pair.patch}</p>
      </details>
      <label><input type="checkbox" checked={full} onChange={event => setFull(event.currentTarget.checked)} /> Tüm dosyayı göster</label>
      <div className="grid min-w-0 grid-cols-2 gap-2">
        {(["before", "after"] as const).map(side => {
          const lines = pair[side];
          const end = lines.length - pair.suffix;
          const start = full ? 0 : Math.max(0, pair.prefix - 3);
          return <div key={side} className="min-w-0">
            <h5>{side === "before" ? "Önce" : "Sonra"}</h5>
            <pre className="max-h-96 overflow-auto text-xs">{lines.slice(start, full ? lines.length : end + 3).map((line, i) => {
              const index = start + i;
              const changed = index >= pair.prefix && index < end;
              return <span key={index} className={"block " + (changed ? side === "before" ? "bg-red-950" : "bg-green-950" : "")}>
                {index + 1} {changed ? side === "before" ? "−" : "+" : " "} <bdi>{displaySourceText(line)}</bdi>
              </span>;
            })}</pre>
          </div>;
        })}
      </div>
    </div>}
  </section>;
}
