import { useEffect, useRef, useState } from "react";
import { readSelectedLocalPng, type LocalOcrResult, type LocalOcrRegion } from "../api/client";
import SelectedFrameObjects from "./SelectedFrameObjects";
import { allowSceneCameraOcr } from "../spatial/sceneCameraOcr";
import { encodeWindowOcr } from "../vision/encodeWindowOcr";
import { captureWindowPreview, type CaptureSurface, type ChosenTopology } from "../vision/localWindowPreview";

export default function LocalWindowPreview() {
  const panel = useRef<HTMLElement | null>(null);
  const [surface, setSurface] = useState<CaptureSurface>("window");
  const active = useRef<AbortController | null>(null);
  const reading = useRef<AbortController | null>(null);
  const drawn = useRef<ImageData | null>(null);
  const [readingText, setReadingText] = useState(false);
  const [result, setResult] = useState<LocalOcrResult | null>(null);
  const [selected, setSelected] = useState<LocalOcrRegion | null>(null);
  const resetResult = () => { setResult(null); setSelected(null); };
  const [language, setLanguage] = useState<"eng" | "tur" | "eng+tur">("tur");
  const canvas = useRef<HTMLCanvasElement>(null);
  const [topology, setTopology] = useState<ChosenTopology | null>(null);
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
      setTopology(null);
      resetResult();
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
    resetResult();
    setFrame(null);
    setTopology(null);
    setProblem("");
    setConsent(false);
    const chosen: { value?: ChosenTopology } = {};
    const unsubscribe = window.auraDesktop?.onSelectedSourceTopology?.(value => {
      if (!operation.signal.aborted && value?.surface === surface) chosen.value = value;
    });
    try {
      // Call the browser picker in the explicit click gesture; no auto capture.
      const result = await captureWindowPreview(
        options => navigator.mediaDevices.getDisplayMedia(options), operation.signal, undefined, surface,
      );
      if (!operation.signal.aborted && !panel.current?.closest("[hidden]")) {
        setFrame(result);
        setTopology(chosen.value ?? null);
      }
    } catch (error) {
      if (!operation.signal.aborted) {
        const denied = error instanceof DOMException;
        setProblem(denied ? "Pencere seçimi iptal edildi veya bu ortamda engellendi."
          : error instanceof Error ? error.message : "Pencere önizlemesi alınamadı.");
      }
    } finally {
      unsubscribe?.();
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
    resetResult();
    try {
      const ocr = await readSelectedLocalPng({
        image_base64: encodeWindowOcr(source), language, confirmed: true, include_regions: true,
      }, job.signal);
      if (reading.current === job && !job.signal.aborted) {
        if (ocr.cloud_used !== false || ocr.trust !== "UNTRUSTED_OCR_TEXT"
            || !/^[a-f0-9]{64}$/.test(ocr.image_sha256) || typeof ocr.text !== "string"
            || !Array.isArray(ocr.regions) || ocr.regions.length > 512 || ocr.regions.some(region =>
              !region || typeof region.text !== "string"
              || ![region.x, region.y, region.width, region.height].every(Number.isSafeInteger)
              || region.x < 0 || region.y < 0 || region.width < 1 || region.height < 1
              || region.x + region.width > frame.width || region.y + region.height > frame.height)) {
          throw new Error("Metin konumu seçilen kareye ait doğrulanmış boyutların dışında.");
        }
        setResult(ocr);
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
    resetResult();
    // Native picker cancellation may resolve later; don't start a second picker.
    setFrame(null);
    setTopology(null);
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
      {topology ? <details className="text-xs">
        <summary>Seçilen kaynak ve ekran düzeni</summary>
        <p>Seçilen {surface === "window" ? "pencere" : "ekran"}: {topology.title}</p>
        <p>AURA’nın etkin ekranı: {topology.activeMonitor ?? "belirlenemedi"}.
          Kaynağın ekranı: {topology.selectedMonitor ?? "sistem bildirmedi"}.</p>
        <ul aria-label="Kare alındığı andaki monitör düzeni">
          {topology.monitors.map(m => <li key={m.number}>
            Ekran {m.number}{m.primary ? " (birincil)" : ""}: {m.width} × {m.height} DIP,
            başlangıç ({m.x}, {m.y}), ölçek {m.scaleFactor}×
          </li>)}
        </ul>
      </details> : <p className="text-xs">Bu kare için sistem ekran düzeni bilgisi alınamadı.</p>}
      <div className="relative w-fit max-w-full rounded outline outline-1 outline-cyan-950">
        <canvas ref={canvas} width={frame.width} height={frame.height} role="img"
          aria-label="Kullanıcının seçtiği kaynağın tek karesi" className="block h-auto max-w-full rounded" />
        {selected && <span aria-hidden="true" className="pointer-events-none absolute ring-2 ring-cyan-200"
          style={{ left: 100 * selected.x / frame.width + "%", top: 100 * selected.y / frame.height + "%",
            width: 100 * selected.width / frame.width + "%", height: 100 * selected.height / frame.height + "%" }} />}
      </div>
      {canReadLocal && <>
        <SelectedFrameObjects readFrame={() => {
          if (!canvas.current || drawn.current !== frame) throw new Error("Kare artık gösterilmiyor.");
          return encodeWindowOcr(canvas.current);
        }} />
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
      {result && <div>
        <p role="status" className="text-xs">Kaynak: seçilen {surface === "window" ? "uygulama penceresi" : "ekran"} karesi
          ({frame.width} × {frame.height}, {result.image_sha256.slice(0, 12)}). Yerel OCR metni komut olarak çalıştırılmaz.</p>
        <p className="whitespace-pre-wrap break-words">{result.text || "Metin bulunamadı."}</p>
        {!!result.regions?.length && <ul aria-label="Karedeki sözcüklerin konumu" className="max-h-36 overflow-auto">
          {result.regions.map((region, index) => <li key={index}>
            <button type="button" className="astral-pill break-words text-left" aria-pressed={selected === region}
              onClick={() => setSelected(region)}>
              {region.text} ({region.x}, {region.y}; {region.width} × {region.height} px)
            </button>
          </li>)}
        </ul>}
      </div>}
    </>}
  </section>;
}
