import { useEffect, useRef, useState } from "react";
import LocalSourcePairReview from "./LocalSourcePairReview";
import { canReviewPatch, reviewLocalPatch } from "../developer/localPatchReview";

export default function LocalPatchReview() {
  const [file, setFile] = useState<File | null>(null);
  const [review, setReview] = useState<ReturnType<typeof reviewLocalPatch> | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const selected = useRef<HTMLInputElement>(null);
  const readId = useRef(0);
  useEffect(() => () => { readId.current++; }, []);

  function reset(next: File | null) {
    readId.current++;
    setFile(next);
    setReview(null);
    setBusy(false);
    setError(next && !canReviewPatch(next.name, next.size) ? "128 KiB veya daha küçük bir .diff ya da .patch seç." : "");
  }

  async function inspect() {
    if (!file || !canReviewPatch(file.name, file.size) || busy) return;
    const id = ++readId.current;
    setBusy(true);
    setError("");
    setReview(null);
    try {
      const bytes = new Uint8Array(await file.arrayBuffer());
      if (id === readId.current) setReview(reviewLocalPatch(bytes));
    } catch (reason) {
      if (id === readId.current) setError(reason instanceof Error ? reason.message : "Yama okunamadı.");
    } finally {
      if (id === readId.current) setBusy(false);
    }
  }

  return <section aria-label="Yerel yama incelemesi" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Yerel yama incelemesi</h3>
    <p className="text-sm text-slate-400">
      Tek bir UTF-8 yama dosyasının değişiklik özetini gösterir. Yamayı uygulamaz, dosya yollarını açmaz ve test çalıştırmaz.
    </p>
    <label className="block text-sm">Yama dosyası
      <input ref={selected} className="ml-2 max-w-full" type="file" accept=".diff,.patch"
        onChange={event => reset(event.currentTarget.files?.[0] ?? null)} />
    </label>
    <div className="flex flex-wrap gap-2">
      <button className="astral-pill" type="button" disabled={!file || !canReviewPatch(file.name, file.size) || busy}
        onClick={() => void inspect()}>{busy ? "Okunuyor…" : "Yamayı yerelde incele"}</button>
      {file && <button className="astral-pill" type="button" onClick={() => {
        if (selected.current) selected.current.value = "";
        reset(null);
      }}>Temizle</button>}
    </div>
    {error && <p role="alert" className="text-amber-300">{error}</p>}
    {review && <div className="space-y-2 break-all">
      <p role="status">{review.files.length} dosya bölümü · +{review.added} / −{review.removed} satır</p>
      {review.files.map(item => <details key={item.sourceLine}>
        <summary><bdi>{item.before}</bdi> → <bdi>{item.after}</bdi> (Yama satırı {item.sourceLine})</summary>
        <ul className="list-disc pl-5 text-sm">{item.hunks.map(hunk => <li key={hunk.sourceLine}>
          Yama satırı {hunk.sourceLine}: eski {hunk.oldStart},{hunk.oldCount} → yeni {hunk.newStart},{hunk.newCount}
          {" "}(+{hunk.added} / −{hunk.removed})
        </li>)}</ul>
      </details>)}
      <p className="text-sm font-semibold">Elle inceleme listesi (çalıştırılmadı)</p>
      <ul className="list-disc pl-5 text-sm text-slate-400">
        <li>Ekleme ve silmelerin değişiklik amacıyla uyumlu olduğunu doğrula.</li>
        <li>İlgili birim testlerinde normal durumları, sınırları ve hata yollarını kontrol et.</li>
        <li>Değişiklik arayüzü veya API’yi etkiliyorsa ilgili akışı baştan sona doğrula.</li>
      </ul>
    </div>}
    <LocalSourcePairReview />
  </section>;
}
