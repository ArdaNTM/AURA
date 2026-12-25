import { useEffect, useRef, useState } from "react";
import { readSelectedLocalPng } from "../api/client";
import { allowSceneCameraOcr } from "../spatial/sceneCameraOcr";
import { encodeWindowOcr } from "../vision/encodeWindowOcr";
import { captureWindowPreview, type CaptureSurface } from "../vision/localWindowPreview";

export default function LocalWindowPreview() {
  const panel = useRef<HTMLElement | null>(null);
  const [surface, setSurface] = useState<CaptureSurface>("window");
  const active = useRef<AbortController | null>(null);
  const reading = useRef<AbortController | null>(null);
  const drawn = useRef<ImageData | null>(null);
  const [readingText, setReadingText] = useState(false);
  const [result, setResult] = useState("");
  const [language, setLanguage] = useState<"eng" | "tur" | "eng+tur">("tur");
  const canvas = useRef<HTMLCanvasElement>(null);
  const [frame, setFrame] = useState<ImageData | null>(null);
  const [working, setWorking] = useState(false);
  const [consent, setConsent] = useState(false);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    const reset = () => {
      active.current?.abort();
      reading.current?.abort();
      reading.current = null;
      drawn.current = null;
      setReadingText(false);
      setFrame(null);
      setResult("");
      setProblem("");
      setConsent(false);
    };
    const hide = () => { if (document.visibilityState !== "visible") reset(); };
    const host = panel.current?.closest(".astral-drawer-section");
    const observer = new MutationObserver(() => { if (host?.hasAttribute("hidden")) reset(); });
    if (host) observer.observe(host, { attributes: true, attributeFilter: ["hidden"] });
    document.addEventListener("visibilitychange", hide);
    return () => {
      observer.disconnect();
      document.removeEventListener("visibilitychange", hide);
      active.current?.abort();
      active.current = null;
      reading.current?.abort();
      reading.current = null;
      drawn.current = null;
    };
  }, []);
  useEffect(() => {
    const context = canvas.current?.getContext("2d", { alpha: false });
    if (frame && context) {
      context.putImageData(frame, 0, 0);
      drawn.current = frame;
    } else {
      drawn.current = null;
    }
  }, [frame]);
  const supported = typeof navigator !== "undefined" && typeof navigator.mediaDevices?.getDisplayMedia === "function";

  const canReadLocal = typeof window !== "undefined" &&
    allowSceneCameraOcr(window.location, window.top === window, window.isSecureContext);

  async function pickWindow() {
    if (!supported || active.current || !consent) return;
    if (panel.current?.closest("[hidden]")) return;
    const operation = new AbortController();
    active.current = operation;
    setWorking(true);
    reading.current?.abort();
    reading.current = null;
    drawn.current = null;
    setReadingText(false);
    setResult("");
    setFrame(null);
    setProblem("");
    setConsent(false);
    try {
      // Call the browser picker in the explicit click gesture; no auto capture.
      const result = await captureWindowPreview(
        options => navigator.mediaDevices.getDisplayMedia(options), operation.signal, undefined, surface,
      );
      if (!operation.signal.aborted && !panel.current?.closest("[hidden]")) setFrame(result);
    } catch (error) {
      if (!operation.signal.aborted) {
        const denied = error instanceof DOMException;
        setProblem(denied ? "Pencere seçimi iptal edildi veya bu ortamda engellendi."
          : error instanceof Error ? error.message : "Pencere önizlemesi alınamadı.");
      }
    } finally {
      if (active.current === operation) {
        active.current = null;
        setWorking(false);
      }
    }
  }

  async function readPreview() {
    const source = canvas.current;
    if (!canReadLocal || !frame || !source || drawn.current !== frame
        || active.current || reading.current || document.visibilityState !== "visible") return;
    const job = new AbortController();
    reading.current = job;
    setReadingText(true);
    setProblem("");
    setResult("");
    try {
      const ocr = await readSelectedLocalPng({
        image_base64: encodeWindowOcr(source), language, confirmed: true,
      }, job.signal);
      if (reading.current === job && !job.signal.aborted) {
        setResult(ocr.text || "Metin bulunamadı.");
      }
    } catch (error) {
      if (reading.current === job && !job.signal.aborted) {
        setProblem(error instanceof Error ? error.message : "Yerel OCR çalışmadı.");
      }
    } finally {
      if (reading.current === job) {
        reading.current = null;
        setReadingText(false);
      }
    }
  }

  function cancelOrClear() {
    active.current?.abort();
    reading.current?.abort();
    reading.current = null;
    drawn.current = null;
    setReadingText(false);
    setResult("");
    // Native picker cancellation may resolve later; don't start a second picker.
    setFrame(null);
    setProblem("");
    setConsent(false);
  }

  return <section ref={panel} aria-label="Yerel ekran veya pencere önizlemesi" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Ekran veya pencereden tek kare</h3>
    <p className="text-sm text-slate-400">Seçtiğin ekran veya pencereden bir kare alır, paylaşımı hemen durdurur. Kamera, ses veya kalıcı kayıt kullanılmaz. Metin okuma ayrı bir tıklama gerektirir.</p>
    {!supported && <p role="status">Bu ortam pencere seçimini desteklemiyor. İstersen kendi kaydettiğin görseli Görüntü stüdyosunda yerelde açabilirsin.</p>}
    {supported && <>
      <label className="block text-sm">Kaynak türü <select value={surface} disabled={working}
        onChange={event => {
          cancelOrClear();
          setSurface(event.currentTarget.value === "monitor" ? "monitor" : "window");
        }}>
        <option value="window">Uygulama penceresi</option>
        <option value="monitor">Tek ekran</option>
      </select></label>
      <label className="flex items-start gap-2 text-sm text-slate-300">
        <input type="checkbox" checked={consent} disabled={working} onChange={event => setConsent(event.currentTarget.checked)} />
        Yalnızca benim seçeceğim {surface === "window" ? "uygulama penceresinden" : "ekrandan"} tek kare alınmasına izin veriyorum.
      </label>
      <button type="button" className="astral-pill" disabled={!consent || working} onClick={() => void pickWindow()}>
        {working ? "Kaynak seçimi bekleniyor…" : "Kaynağı seç ve tek kare al"}
      </button>
    </>}
    {(frame || working) && <button type="button" className="astral-pill" onClick={cancelOrClear}>
      {working ? "Önizlemeyi iptal et" : "Kareyi temizle"}
    </button>}
    {problem && <p role="alert" className="text-amber-300">{problem}</p>}
    {frame && <>
      <p role="status" className="text-xs text-slate-400">Tek kare yerelde hazır. Ekran paylaşımı kapatıldı.</p>
      <canvas ref={canvas} width={frame.width} height={frame.height} role="img"
        aria-label="Kullanıcının seçtiği kaynağın tek karesi" className="h-auto max-w-full rounded border border-cyan-950" />
      {canReadLocal && <>
        <label className="block text-xs">Metin okuma dili <select value={language} disabled={readingText}
          onChange={event => {
            const next = event.currentTarget.value;
            if (next === "tur" || next === "eng" || next === "eng+tur") setLanguage(next);
          }}>
          <option value="tur">Türkçe</option><option value="eng">İngilizce</option>
          <option value="eng+tur">Türkçe ve İngilizce</option>
        </select></label>
        <button type="button" className="astral-pill" disabled={readingText} onClick={() => void readPreview()}>
          {readingText ? "Yerelde okunuyor…" : "Önizlemedeki metni yerelde oku"}
        </button>
      </>}
      {result && <div role="status"><p className="text-xs">Yerel OCR sonucu. Metin komut olarak çalıştırılmaz.</p>
        <p className="whitespace-pre-wrap break-words">{result}</p></div>}
    </>}
  </section>;
}
