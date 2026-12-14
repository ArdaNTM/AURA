import { useEffect, useRef, useState } from "react";
import { canDescribeLocalProductFrame, describeLocalProductFrame } from "../api/client";
import type { ProductFrameObservation } from "../spatial/productFrame";

const pngPrefix = "data:image/png;base64,";
const maxEdge = 960;
const maxBase64 = 4 * 1024 * 1024;

async function toReviewPng(blob: Blob): Promise<string> {
  const bitmap = await createImageBitmap(blob);
  const canvas = document.createElement("canvas");
  try {
    const scale = Math.min(1, maxEdge / Math.max(bitmap.width, bitmap.height));
    canvas.width = Math.max(1, Math.round(bitmap.width * scale));
    canvas.height = Math.max(1, Math.round(bitmap.height * scale));
    const context = canvas.getContext("2d", { alpha: false });
    if (!context) throw new Error("Önizleme hazırlanamadı.");
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    const png = canvas.toDataURL("image/png");
    if (!png.startsWith(pngPrefix) || png.length <= pngPrefix.length || png.length - pngPrefix.length > maxBase64) {
      throw new Error("Görüntü boyutu sınırı aşıldı.");
    }
    return png.slice(pngPrefix.length);
  } finally { bitmap.close(); canvas.width = canvas.height = 0; }
}

export default function LocalVideoFrameProduct({ blob }: { blob: Blob }) {
  const pending = useRef<AbortController | null>(null);
  const revision = useRef(0);
  const [image, setImage] = useState<string>();
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<ProductFrameObservation>();
  const [error, setError] = useState("");
  useEffect(() => () => { revision.current++; pending.current?.abort(); }, []);

  function clear() {
    revision.current++;
    pending.current?.abort();
    pending.current = null;
    setImage(undefined);
    setResult(undefined);
    setError("");
    setBusy(false);
  }

  async function prepare() {
    if (!canDescribeLocalProductFrame() || document.visibilityState !== "visible") return;
    const run = ++revision.current;
    setBusy(true);
    setError("");
    try {
      const png = await toReviewPng(blob);
      if (run === revision.current && document.visibilityState === "visible") setImage(png);
    } catch { if (run === revision.current) setError("Görüntü modeli için kare hazırlanamadı."); }
    finally { if (run === revision.current) setBusy(false); }
  }

  async function inspect() {
    if (!image || pending.current || result || document.visibilityState !== "visible") return;
    const job = new AbortController();
    const run = revision.current;
    pending.current = job;
    setBusy(true);
    setError("");
    try {
      const observation = await describeLocalProductFrame(image, job.signal);
      if (run === revision.current && !job.signal.aborted) setResult(observation);
    } catch {
      if (run === revision.current && !job.signal.aborted) setError("Yerel görüntü modeli kareyi inceleyemedi.");
    } finally {
      if (pending.current === job) { pending.current = null; setBusy(false); }
    }
  }

  if (!canDescribeLocalProductFrame()) return null;
  return <section className="space-y-2" aria-label="Video karesinde nesne tanıma">
    {!image && <button className="astral-pill" type="button" disabled={busy}
      onClick={event => { if (event.nativeEvent.isTrusted) void prepare(); }}>Kareyi nesne tanıma için hazırla</button>}
    {image && <>
      <p>Yalnız bu küçültülmüş PNG yerel modele gönderilir. Video ve ses gönderilmez.</p>
      <img src={pngPrefix + image} className="max-h-60 max-w-full" alt="Yerel modele göndermek için seçilen kare" />
      <button className="astral-pill" type="button" disabled={busy || !!result}
        onClick={event => { if (event.nativeEvent.isTrusted) void inspect(); }}>Bu video karesini yerel modele gönder</button>
      <button className="astral-pill" type="button" onClick={clear}>Nesne incelemesini temizle</button>
    </>}
    {busy && <p role="status">{image ? "Yerel model inceliyor…" : "Kare hazırlanıyor…"}</p>}
    {error && <p role="alert">{error}</p>}
    {result && <p role="status">{result.kind === "no_product" ? "Model tanımlanabilir bir ürün bulamadı."
      : (result.kind === "uncertain" ? "Nesne belirsiz: " : "Model tahmini: ") + result.description}
      {" "}Bu sonuç katalog doğrulaması değildir.</p>}
  </section>;
}
