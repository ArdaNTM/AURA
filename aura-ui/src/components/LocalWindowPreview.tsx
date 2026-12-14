import { useEffect, useRef, useState } from "react";
import { readSelectedLocalPng } from "../api/client";
import { allowSceneCameraOcr } from "../spatial/sceneCameraOcr";
import { copyWindowOcrRegion, encodeWindowOcr, type WindowOcrRegion } from "../vision/encodeWindowOcr";
import { parseOcrPreviewLines, type OcrPreviewLine } from "../vision/localOcrLines";
import { verifyLocalOcrCrop, type LocalOcrSource } from "../vision/localOcrEvidence";
import LocalOcrEvidenceExport from "./LocalOcrEvidenceExport";
import LocalOcrDocumentReview from "./LocalOcrDocumentReview";
import { MAX_OCR_DOCUMENT_SECTIONS, reviewOcrSection, type LocalOcrDocumentSection } from "../vision/localOcrDocument";
import { initialOcrImageRegion, MAX_LOCAL_OCR_CROP_SIDE, readLocalOcrImage, selectLocalOcrPages } from "../vision/localOcrImage";
import { cropMasks, MAX_VISION_REDACTIONS } from "../vision/visionRedaction";
import { projectOcrReview } from "../vision/projectOcrReview";
import { captureWindowPreview } from "../vision/localWindowPreview";

const REGION_LABELS = {
  x: "Soldan başlangıç", y: "Üstten başlangıç", width: "Bölge genişliği", height: "Bölge yüksekliği",
} as const;
const FIELDS = Object.keys(REGION_LABELS) as Array<keyof WindowOcrRegion>;

type ApprovedCrop = { frame: ImageData; pixels: ImageData; region: WindowOcrRegion };

export default function LocalWindowPreview() {
  const active = useRef<AbortController | null>(null);
  const reading = useRef<AbortController | null>(null);
  const drawn = useRef<ImageData | null>(null);
  const approved = useRef<ApprovedCrop | null>(null);
  const encoded = useRef<{ crop: ApprovedCrop; png: string } | null>(null);
  const drag = useRef<{ x: number; y: number; pointer: number } | null>(null);
  const cropCanvas = useRef<HTMLCanvasElement>(null);
  const [crop, setCrop] = useState<ApprovedCrop | null>(null);
  const [region, setRegion] = useState<WindowOcrRegion | null>(null);
  const [masks, setMasks] = useState<WindowOcrRegion[]>([]);
  const [maskDraft, setMaskDraft] = useState<WindowOcrRegion | null>(null);
  const [readingText, setReadingText] = useState(false);
  const [result, setResult] = useState("");
  const [ocrHasText, setOcrHasText] = useState(false);
  const [resultAdded, setResultAdded] = useState(false);
  const [documentSections, setDocumentSections] = useState<LocalOcrDocumentSection[]>([]);
  const sectionSerial = useRef(0);
  const [locateLines, setLocateLines] = useState(false);
  const [lines, setLines] = useState<OcrPreviewLine[]>([]);
  const [evidenceSource, setEvidenceSource] = useState<LocalOcrSource | null>(null);
  const [selectedLine, setSelectedLine] = useState<number | null>(null);
  const highlighted = selectedLine === null ? null : lines[selectedLine];
  const [language, setLanguage] = useState<"eng" | "tur" | "eng+tur">("tur");
  const canvas = useRef<HTMLCanvasElement>(null);
  const [frame, setFrame] = useState<ImageData | null>(null);
  const surfaceLine = frame && crop && crop.frame === frame && evidenceSource && highlighted
    ? projectOcrReview(frame, crop.region, highlighted) : null;
  const [working, setWorking] = useState<"window" | "file" | null>(null);
  const [fileSource, setFileSource] = useState(false);
  const [pages, setPages] = useState<File[]>([]);
  const [pdf, setPdf] = useState<{ file: File; count: number } | null>(null);
  const [currentPage, setCurrentPage] = useState<number | null>(null);
  const [consent, setConsent] = useState(false);
  const [tabConsent, setTabConsent] = useState(false);
  const [problem, setProblem] = useState("");
  useEffect(() => {
    const hide = (event: Event | true) => {
      if (event !== true && document.visibilityState === "visible") return;
      active.current?.abort();
      reading.current?.abort();
      reading.current = null;
      drawn.current = null;
      approved.current = encoded.current = drag.current = null;
      setCrop(null);
      setRegion(null);
      setMasks([]);
      setMaskDraft(null);
      setReadingText(false);
      setFrame(null);
      setFileSource(false);
      setPages([]);
      setPdf(null);
      setCurrentPage(null);
      setResult("");
      setOcrHasText(false);
      setResultAdded(false);
      setLines([]);
      setEvidenceSource(null);
      setSelectedLine(null);
      setDocumentSections([]);
      setProblem("");
      setConsent(false);
      setTabConsent(false);
    };
    const clearPage = () => hide(true);
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", clearPage);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", clearPage);
      approved.current = encoded.current = drag.current = null;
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
  useEffect(() => {
    encoded.current = null;
    const target = cropCanvas.current;
    const context = target?.getContext("2d", { alpha: false });
    if (!crop || !target || !context || approved.current !== crop) return;
    try {
      context.putImageData(crop.pixels, 0, 0);
      encoded.current = { crop, png: encodeWindowOcr(target) };
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Okuma alanı hazırlanamadı.");
    }
  }, [crop]);

  function clearCrop() {
    reading.current?.abort();
    reading.current = null;
    approved.current = encoded.current = null;
    drag.current = null;
    setCrop(null);
    setReadingText(false);
    setResult("");
    setOcrHasText(false);
    setResultAdded(false);
    setLines([]);
    setEvidenceSource(null);
    setSelectedLine(null);
    setProblem("");
  }

  function chooseRegion(selected: WindowOcrRegion) {
    clearCrop();
    setRegion(selected);
  }

  function previewRegion() {
    if (!canReadLocal || !frame || !region || drawn.current !== frame || active.current || maskDraft
        || document.visibilityState !== "visible") return;
    clearCrop();
    try {
      const pixels = copyWindowOcrRegion(frame, region, masks);
      const next = { frame, pixels: new ImageData(pixels, region.width, region.height), region };
      approved.current = next;
      setCrop(next);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Okuma alanı hazırlanamadı.");
    }
  }

  function startMask() {
    if (!frame || !region || masks.length >= MAX_VISION_REDACTIONS) return;
    clearCrop();
    setMaskDraft({
      x: Number.isSafeInteger(region.x) ? Math.min(frame.width - 1, Math.max(0, region.x)) : 0,
      y: Number.isSafeInteger(region.y) ? Math.min(frame.height - 1, Math.max(0, region.y)) : 0,
      width: 1, height: 1,
    });
  }

  function addMask() {
    if (!frame || !maskDraft || masks.length >= MAX_VISION_REDACTIONS) return;
    clearCrop();
    const entireFrame = { x: 0, y: 0, width: frame.width, height: frame.height };
    try {
      // Validate in source coordinates even if the current read region differs.
      cropMasks(entireFrame, entireFrame, [maskDraft]);
      setMasks([...masks, maskDraft]);
      setMaskDraft(null);
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Gizleme alanı eklenemedi.");
    }
  }

  function point(event: React.PointerEvent<HTMLCanvasElement>, source: ImageData) {
    const box = event.currentTarget.getBoundingClientRect();
    return {
      x: Math.max(0, Math.min(source.width - 1, Math.floor((event.clientX - box.left) * source.width / box.width))),
      y: Math.max(0, Math.min(source.height - 1, Math.floor((event.clientY - box.top) * source.height / box.height))),
    };
  }

  const supported = typeof navigator !== "undefined" && typeof navigator.mediaDevices?.getDisplayMedia === "function";

  const canReadLocal = typeof window !== "undefined" &&
    allowSceneCameraOcr(window.location, window.top === window, window.isSecureContext);

  async function pickWindow(surface: "window" | "browser") {
    if (!supported || active.current || document.hidden
        || (surface === "window" ? !consent : !tabConsent || !canReadLocal)) return;
    const operation = new AbortController();
    active.current = operation;
    setWorking("window");
    setDocumentSections([]);
    setFileSource(false);
    setPages([]);
    setPdf(null);
    setCurrentPage(null);
    clearCrop();
    drawn.current = null;
    setFrame(null);
    setRegion(null);
    setMasks([]);
    setMaskDraft(null);
    setConsent(false);
    setTabConsent(false);
    try {
      // Call the browser picker in the explicit click gesture; no auto capture.
      const result = await captureWindowPreview(
        options => navigator.mediaDevices.getDisplayMedia(options), operation.signal,
        undefined, surface === "browser", surface,
      );
      if (!operation.signal.aborted && !document.hidden) {
        setFrame(result);
        setRegion({ x: 0, y: 0, width: result.width, height: result.height });
      }
    } catch (error) {
      if (!operation.signal.aborted) {
        const denied = error instanceof DOMException;
        setProblem(denied ? "Pencere seçimi iptal edildi veya bu ortamda engellendi."
          : error instanceof Error ? error.message : "Pencere önizlemesi alınamadı.");
      }
    } finally {
      if (active.current === operation) {
        active.current = null;
        setWorking(null);
      }
    }
  }

  async function pickDocumentPage(pageIndex: number, render: (signal: AbortSignal) => Promise<ImageData>) {
    if (!canReadLocal || active.current || document.visibilityState !== "visible") return;
    const operation = new AbortController();
    active.current = operation;
    setWorking("file");
    setFileSource(false);
    setCurrentPage(null);
    clearCrop();
    drawn.current = null;
    setFrame(null);
    setRegion(null);
    setMasks([]);
    setMaskDraft(null);
    setConsent(false);
    setTabConsent(false);
    try {
      const result = await render(operation.signal);
      if (active.current !== operation || operation.signal.aborted || document.visibilityState !== "visible") return;
      setFileSource(true);
      setCurrentPage(pageIndex);
      setFrame(result);
      setRegion(initialOcrImageRegion(result.width, result.height));
    } catch (error) {
      if (!operation.signal.aborted) {
        setProblem(error instanceof Error ? error.message : "Belge sayfası önizlenemedi.");
      }
    } finally {
      if (active.current === operation) {
        active.current = null;
        setWorking(null);
      }
    }
  }

  function downloadReviewedCrop() {
    const selection = encoded.current;
    if (!canReadLocal || !frame || !selection || drawn.current !== frame
        || selection.crop.frame !== frame || selection.crop !== approved.current || selection.crop.region !== region
        || maskDraft || active.current || reading.current || document.visibilityState !== "visible") return;
    try {
      // Export precisely the reviewed, already rasterized pixels. Do not recapture or invoke OCR.
      const bytes = Uint8Array.from(atob(selection.png), ch => ch.charCodeAt(0));
      const url = URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = "aura-incelenmis-alan.png";
      try {
        document.body.append(anchor);
        anchor.click();
      } finally {
        anchor.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
    } catch {
      setProblem("Önizleme PNG olarak indirilemedi.");
    }
  }

  async function readPreview() {
    const selection = encoded.current;
    if (!canReadLocal || !frame || !selection || drawn.current !== frame
        || selection.crop.frame !== frame || selection.crop !== approved.current || selection.crop.region !== region
        || maskDraft || active.current || reading.current || document.visibilityState !== "visible") return;
    const job = new AbortController();
    reading.current = job;
    setReadingText(true);
    setProblem("");
    setResult("");
    setOcrHasText(false);
    setResultAdded(false);
    setLines([]);
    setEvidenceSource(null);
    setSelectedLine(null);
    try {
      const ocr = await readSelectedLocalPng({
        image_base64: selection.png, language, confirmed: true,
        ...(locateLines ? { line_boxes: true as const } : {}),
      }, job.signal);
      if (reading.current === job && !job.signal.aborted) {
        if (typeof ocr.text !== "string" || ocr.language !== language || ocr.trust !== "UNTRUSTED_OCR_TEXT"
            || ocr.cloud_used !== false || ocr.text.length > 32000) {
          throw new Error("Yerel metin okuma beklenmeyen bir yanıt verdi.");
        }
        if (locateLines) {
          const { width, height } = selection.crop.region;
          const reviewedLines = parseOcrPreviewLines(ocr.lines, { width, height }, ocr.text);
          const digest = ("image_sha256" in ocr) ? ocr.image_sha256 : null;
          const sha256 = await verifyLocalOcrCrop(selection.png, digest);
          if (reading.current !== job || job.signal.aborted || encoded.current !== selection
              || document.visibilityState !== "visible") return;
          setLines(reviewedLines);
          setEvidenceSource({ language, sha256, width, height });
        }
        if (document.visibilityState !== "visible") return;
        setOcrHasText(Boolean(ocr.text.trim()));
        setResult(ocr.text.trim() ? ocr.text : "Metin bulunamadı.");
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

  function appendResult() {
    if (!fileSource || currentPage === null || !ocrHasText || resultAdded || reading.current
        || document.visibilityState !== "visible" || documentSections.length >= MAX_OCR_DOCUMENT_SECTIONS) return;
    try {
      const text = reviewOcrSection(highlighted?.text ?? result);
      const next = { id: ++sectionSerial.current, page: currentPage + 1, text };
      setDocumentSections(previous => previous.length < MAX_OCR_DOCUMENT_SECTIONS ? [...previous, next] : previous);
      setResultAdded(true);
      setProblem("");
    } catch (error) {
      setProblem(error instanceof Error ? error.message : "Metin bölümü eklenemedi.");
    }
  }

  function cancelOrClear() {
    active.current?.abort();
    clearCrop();
    drawn.current = null;
    setRegion(null);
    setMasks([]);
    setMaskDraft(null);
    // Native picker cancellation may resolve later; don't start a second picker.
    setFrame(null);
    setFileSource(false);
    setPages([]);
    setPdf(null);
    setCurrentPage(null);
    setDocumentSections([]);
    setProblem("");
    setConsent(false);
    setTabConsent(false);
  }

  function pickPages(files: FileList | null, input: HTMLInputElement) {
    if (!files || !files.length || active.current) { input.value = ""; return; }
    cancelOrClear();
    try { setPages(selectLocalOcrPages(files)); }
    catch (error) {
      setProblem(error instanceof Error ? error.message : "Belge sayfaları açılamadı.");
    } finally { input.value = ""; }
  }

  async function pickPdf(file: File) {
    if (!canReadLocal || active.current || document.visibilityState !== "visible") return;
    cancelOrClear();
    const operation = new AbortController();
    active.current = operation;
    setWorking("file");
    try {
      const { inspectLocalOcrPdf } = await import("../vision/readLocalOcrPdf");
      const count = await inspectLocalOcrPdf(file, operation.signal);
      if (active.current !== operation || operation.signal.aborted || document.visibilityState !== "visible") return;
      setPdf({ file, count });
    } catch (error) {
      if (!operation.signal.aborted) {
        setProblem(error instanceof Error ? error.message : "PDF açılamadı.");
      }
    } finally {
      if (active.current === operation) {
        active.current = null;
        setWorking(null);
      }
    }
  }

  return <section aria-label="Yerel pencere önizlemesi" className="space-y-3 rounded border border-cyan-900 p-4">
    <h3 className="font-semibold text-cyan-100">Yerel belge veya pencere OCR’si</h3>
    <p className="text-sm text-slate-400">Seçtiğin uygulama penceresinden bir kare alır, paylaşımı hemen durdurur. Kamera, ses veya kalıcı kayıt kullanılmaz. Metin okuma ayrı bir tıklama gerektirir.</p>
    {!supported && <p role="status">Bu ortam pencere seçimini desteklemiyor.</p>}
    {canReadLocal && <>
      <label className="block text-sm text-slate-300">
        Pencere paylaşmadan yerel belge sayfalarını seç
        <input type="file" aria-label="Yerel OCR için belge görüntüleri" multiple accept="image/png,image/jpeg,.png,.jpg,.jpeg"
          className="block" disabled={!!working} onChange={event => pickPages(event.currentTarget.files, event.currentTarget)} />
        <span className="block text-xs text-slate-400">En çok 6 PNG/JPEG sayfası, toplam 24 MB. Sayfayı açmak veri göndermez; yalnız onayladığın kırpım yerel OCR tarafından okunur.</span>
      </label>
      <label className="block text-sm text-slate-300">
        Taranmış PDF seç
        <input type="file" aria-label="Yerel OCR için PDF dosyası" accept="application/pdf,.pdf"
          className="block" disabled={!!working} onChange={event => {
            const file = event.currentTarget.files?.[0];
            event.currentTarget.value = "";
            if (file) void pickPdf(file);
          }} />
        <span className="block text-xs text-slate-400">En çok 4 MB ve 24 sayfa. PDF yerelde açılır; yalnız seçili sayfayı önizlersin.</span>
      </label>
      {pdf && <div className="flex flex-wrap gap-2" role="group" aria-label="PDF sayfaları">
        {Array.from({ length: pdf.count }, (_, index) => <button key={index} type="button" className="astral-pill"
          aria-pressed={currentPage === index} disabled={!!working || currentPage === index}
          onClick={() => void pickDocumentPage(index, async signal => {
            const { readLocalOcrPdfPage } = await import("../vision/readLocalOcrPdf");
            return readLocalOcrPdfPage(pdf.file, index + 1, signal);
          })}>
          PDF sayfası {index + 1} / {pdf.count}
        </button>)}
      </div>}
      {pages.length > 0 && <div className="flex flex-wrap gap-2" role="group" aria-label="Belge sayfaları">
        {pages.map((file, index) => <button key={index} type="button" className="astral-pill"
          aria-pressed={currentPage === index} disabled={!!working || currentPage === index}
          onClick={() => void pickDocumentPage(index, signal => readLocalOcrImage(file, signal))}>Sayfa {index + 1} / {pages.length}</button>)}
      </div>}
    </>}
    {supported && <>
      <label className="flex items-start gap-2 text-sm text-slate-300">
        <input type="checkbox" checked={consent} disabled={!!working} onChange={event => setConsent(event.currentTarget.checked)} />
        Yalnızca benim seçeceğim uygulama penceresinden tek kare alınmasına izin veriyorum.
      </label>
      <button type="button" className="astral-pill" disabled={!consent || !!working} onClick={event => { if (event.nativeEvent.isTrusted) void pickWindow("window"); }}>
        {working === "window" ? "Pencere seçimi bekleniyor…" : "Pencereyi seç ve tek kare al"}
      </button>
      {canReadLocal && <>
        <label className="flex items-start gap-2 text-sm text-slate-300">
          <input type="checkbox" checked={tabConsent} disabled={!!working} onChange={event => setTabConsent(event.currentTarget.checked)} />
          Seçeceğim tarayıcı sekmesinden tek kare alınmasına izin veriyorum. Ses alınmaz; kare önce yerelde açılır.
        </label>
        <button type="button" className="astral-pill" disabled={!tabConsent || !!working}
          onClick={event => { if (event.nativeEvent.isTrusted) void pickWindow("browser"); }}>Sekmeyi seç ve tek kare al</button>
      </>}
    </>}
    {(frame || working || pages.length > 0 || pdf) && <button type="button" className="astral-pill" onClick={cancelOrClear}>
      {working ? "Önizlemeyi iptal et" : pages.length || pdf ? "Belge oturumunu temizle" : "Kareyi temizle"}
    </button>}
    {problem && <p role="alert" className="text-amber-300">{problem}</p>}
    {frame && <>
      <p role="status" className="text-xs text-slate-400">{fileSource ? `Sayfa ${(currentPage ?? 0) + 1} yerelde hazır. Pencere paylaşımı açılmadı.` : "Tek kare yerelde hazır. Paylaşım kapatıldı."}</p>
      <div className="relative w-fit max-w-full">
      <canvas ref={canvas} width={frame.width} height={frame.height} role="img"
        aria-label={fileSource ? "Kullanıcının seçtiği belge sayfası" : "Kullanıcının seçtiği pencere veya sekmenin tek karesi"}
        className={canReadLocal ? "h-auto max-w-full touch-none cursor-crosshair outline outline-1 outline-cyan-950" : "h-auto max-w-full rounded border border-cyan-950"}
        onPointerDown={event => {
          if (!canReadLocal || !event.isPrimary || event.button !== 0 || !event.currentTarget.clientWidth) return;
          const start = point(event, frame);
          clearCrop();
          drag.current = { ...start, pointer: event.pointerId };
          event.currentTarget.setPointerCapture(event.pointerId);
        }}
        onPointerCancel={() => { drag.current = null; }}
        onPointerUp={event => {
          const start = drag.current;
          if (!start || start.pointer !== event.pointerId) return;
          const end = point(event, frame);
          const selected = {
            x: Math.min(start.x, end.x), y: Math.min(start.y, end.y),
            width: Math.abs(start.x - end.x) + 1, height: Math.abs(start.y - end.y) + 1,
          };
          drag.current = null;
          if (maskDraft) setMaskDraft(selected);
          else chooseRegion(selected);
        }} />
        {masks.length > 0 && <svg aria-hidden="true" viewBox={`0 0 ${frame.width} ${frame.height}`}
          preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full">
          {masks.map((mask, index) => <rect key={index} {...mask} fill="black" />)}
        </svg>}
        {surfaceLine && crop && <svg aria-hidden="true" data-testid="source-ocr-overlay"
          viewBox={`0 0 ${frame.width} ${frame.height}`} preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 h-full w-full">
          <rect {...crop.region} fill="none" stroke="#38bdf8" strokeWidth={2}
            strokeDasharray="5 3" vectorEffect="non-scaling-stroke" />
          <rect {...surfaceLine} fill="#fbbf24" fillOpacity={0.28} stroke="#f59e0b"
            strokeWidth={2} vectorEffect="non-scaling-stroke" />
        </svg>}
      </div>
      {surfaceLine && <p role="status" className="text-xs text-cyan-100">
        Kaynak karede satır {(selectedLine ?? 0) + 1} / {lines.length}: soldan {surfaceLine.x},
        üstten {surfaceLine.y}; {surfaceLine.width} × {surfaceLine.height} px. Yalnız görsel konumdur; işlem yapmaz.
      </p>}
      {canReadLocal && region && <>
        <fieldset className="space-y-2" disabled={!!maskDraft}>
          <legend className="text-sm">Okunacak alanı seç</legend>
          <p className="text-xs text-slate-400">Görselde bir dikdörtgen çiz veya piksel değerlerini gir. Yalnız önizlenen alan okunur (en çok 1280 × 1280 piksel).</p>
          <div className="flex flex-wrap gap-2">
            {FIELDS.map(field => <label key={field} className="flex flex-col gap-1 text-xs">
              {REGION_LABELS[field]}
              <input type="number" step={1} min={field === "x" || field === "y" ? 0 : 1}
                max={field === "x" || field === "width" ? frame.width : frame.height}
                value={Number.isNaN(region[field]) ? "" : region[field]}
                onChange={event => chooseRegion({ ...region, [field]: event.currentTarget.valueAsNumber })}
                className="w-24 rounded bg-slate-950 p-1" />
            </label>)}
          </div>
          <div className="flex flex-wrap gap-2">
            <button type="button" className="astral-pill"
              disabled={frame.width > MAX_LOCAL_OCR_CROP_SIDE || frame.height > MAX_LOCAL_OCR_CROP_SIDE}
              onClick={() => chooseRegion(initialOcrImageRegion(frame.width, frame.height))}>Tüm kareyi seç</button>
            <button type="button" className="astral-pill" onClick={previewRegion}>Okunacak alanı önizle</button>
          </div>
        </fieldset>
        <section className="space-y-2" aria-label="OCR gizleme alanları">
          <p className="text-xs text-slate-400">Hassas alanları okumadan önce karart. Karartılan pikseller ve kırpımın dışı OCR’ye gitmez. Önizlemeyi kontrol et; kaynak dosya değişmez.</p>
          {!maskDraft && <button type="button" className="astral-pill"
            disabled={masks.length >= MAX_VISION_REDACTIONS} onClick={startMask}>Gizleme alanı seç</button>}
          {maskDraft && <fieldset className="space-y-2">
            <legend>Karartılacak alan</legend>
            <p className="text-xs">Kaynak görüntüde dikdörtgen çiz veya piksel değerlerini gir.</p>
            <div className="flex flex-wrap gap-2">
              {FIELDS.map(field => <label key={field} className="flex flex-col gap-1 text-xs">
                Gizleme · {REGION_LABELS[field]}
                <input type="number" step={1} min={field === "x" || field === "y" ? 0 : 1}
                  max={field === "x" || field === "width" ? frame.width : frame.height}
                  value={Number.isNaN(maskDraft[field]) ? "" : maskDraft[field]}
                  onChange={event => {
                    const value = event.currentTarget.valueAsNumber;
                    setMaskDraft({ ...maskDraft, [field]: value });
                    setProblem("");
                  }} className="w-24 rounded bg-slate-950 p-1" />
              </label>)}
            </div>
            <button type="button" className="astral-pill" onClick={addMask}>Alanı karart</button>
            <button type="button" className="astral-pill ml-2" onClick={() => {
              clearCrop();
              setMaskDraft(null);
            }}>Gizleme seçimini iptal et</button>
          </fieldset>}
          {masks.length > 0 && <ol className="flex flex-wrap gap-2" aria-label="Karartılan alanlar">
            {masks.map((mask, index) => <li key={index} className="text-xs">
              <button type="button" className="astral-pill" disabled={!!maskDraft}
                aria-label={`Gizleme alanı ${index + 1} kaldır`}
                onClick={() => {
                  clearCrop();
                  setMasks(masks.filter((_, position) => position !== index));
                }}>{index + 1}. alanı kaldır <span aria-hidden="true">({mask.width} × {mask.height})</span></button>
            </li>)}
          </ol>}
        </section>
        {crop && <div className="relative w-fit max-w-full">
          <canvas ref={cropCanvas} width={crop.region.width} height={crop.region.height} role="img"
            aria-label="Yerel OCR’ye gidecek alanın gerçek piksel önizlemesi" className="block h-auto max-w-full outline outline-1 outline-cyan-800" />
          {highlighted && <svg aria-hidden="true" viewBox={`0 0 ${crop.region.width} ${crop.region.height}`}
            preserveAspectRatio="none" className="pointer-events-none absolute inset-0 h-full w-full">
            <rect x={highlighted.x} y={highlighted.y} width={highlighted.width} height={highlighted.height}
              fill="#fbbf24" fillOpacity={0.28} stroke="#b45309" strokeWidth={2} vectorEffect="non-scaling-stroke" />
          </svg>}
        </div>}
        <label className="block text-xs">Metin okuma dili <select value={language} disabled={readingText}
          onChange={event => {
            const next = event.currentTarget.value;
            if (next === "tur" || next === "eng" || next === "eng+tur") {
              setResult("");
              setOcrHasText(false);
              setResultAdded(false);
              setLines([]);
              setEvidenceSource(null);
              setSelectedLine(null);
              setProblem("");
              setLanguage(next);
            }
          }}>
          <option value="tur">Türkçe</option><option value="eng">İngilizce</option>
          <option value="eng+tur">Türkçe ve İngilizce</option>
        </select></label>
        <label className="flex items-start gap-2 text-sm text-slate-300">
          <input type="checkbox" checked={locateLines} disabled={readingText} onChange={event => {
            setLocateLines(event.currentTarget.checked);
            setResult("");
            setOcrHasText(false);
            setResultAdded(false);
            setLines([]);
            setEvidenceSource(null);
            setSelectedLine(null);
            setProblem("");
          }} />
          Satırları önizleme üzerinde incele
        </label>
        <button type="button" className="astral-pill" disabled={!crop || !!maskDraft || readingText || !!working}
          onClick={event => { if (event.nativeEvent.isTrusted) downloadReviewedCrop(); }}>
          İncelenen alanı PNG olarak indir
        </button>
        <button type="button" className="astral-pill" disabled={!crop || !!maskDraft || readingText} onClick={() => void readPreview()}>
          {readingText ? "Yerelde okunuyor…" : "Önizlemedeki metni yerelde oku"}
        </button>
      </>}
      {result && <div><p role="status" className="text-xs">Yerel OCR sonucu. Metin komut olarak çalıştırılmaz.</p>
        {lines.length > 0 && <div role="group" aria-label="Kaynak karede satır inceleme" className="flex flex-wrap gap-2">
          <button type="button" className="astral-pill" disabled={selectedLine === null || selectedLine === 0}
            onClick={() => { if (selectedLine !== null) setSelectedLine(selectedLine - 1); setResultAdded(false); }}>Önceki satır</button>
          <button type="button" className="astral-pill" disabled={selectedLine === lines.length - 1}
            onClick={() => { setSelectedLine((selectedLine ?? -1) + 1); setResultAdded(false); }}>Sonraki satır</button>
          <button type="button" className="astral-pill" disabled={!surfaceLine}
            onClick={() => canvas.current?.scrollIntoView({ block: "nearest", behavior: "instant" })}>Kaynak kareye git</button>
          <button type="button" className="astral-pill" disabled={selectedLine === null}
            onClick={() => { setSelectedLine(null); setResultAdded(false); }}>Kaynak vurgusunu temizle</button>
        </div>}
        {lines.length > 0 ? <LocalOcrEvidenceExport key={evidenceSource?.sha256 ?? "no-export"}
          source={evidenceSource} lines={lines} highlighted={selectedLine} onHighlight={index => { setSelectedLine(index); setResultAdded(false); }} />
          : <p className="whitespace-pre-wrap break-words">{result}</p>}
        {fileSource && ocrHasText && <button type="button" className="astral-pill mt-2"
          disabled={readingText || resultAdded || documentSections.length >= MAX_OCR_DOCUMENT_SECTIONS}
          onClick={appendResult}>{resultAdded ? "Metin belge taslağına eklendi"
            : highlighted ? "Vurgulanan satırı belge taslağına ekle" : "Okunan alanı belge taslağına ekle"}</button>}
      </div>}
    </>}
    {documentSections.length > 0 && <LocalOcrDocumentReview sections={documentSections} update={setDocumentSections} />}
  </section>;
}
