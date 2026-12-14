import { useCallback, useEffect, useRef, useState } from "react";
import VisualNoteReview from "./vision/VisualNoteReview";
import type { VisualNote, VisualNoteSave } from "./vision/visualNote";
import { cropMasks, intersectPixels, MAX_VISION_REDACTIONS, type PixelRect as Region } from "./vision/visionRedaction";
import { captureWindowPreview } from "./vision/localWindowPreview";

const MAX_LOCAL_BYTES = 12 * 1024 * 1024;
const MAX_SEND_BYTES = 2 * 1024 * 1024;
const MAX_LOCAL_SIDE = 8192;
const MAX_LOCAL_PIXELS = 24 * 1024 * 1024;
const KEY = /^aura-web-[A-Za-z0-9_-]{43}$/;
type ImageDraft = { png: Blob; width: number; height: number };
type Raster = ImageBitmap | HTMLCanvasElement;
const fullRegion = ({ width, height }: Raster): Region => ({ x: 0, y: 0, width, height });
const REGION_LABELS: Record<keyof Region, string> = {
  x: "Soldan başlangıç", y: "Üstten başlangıç", width: "Genişlik", height: "Yükseklik",
};

function disposeRaster(raster: Raster | null) {
  if (raster instanceof HTMLCanvasElement) raster.width = raster.height = 0;
  else raster?.close();
}

function checkedDimensions(data: Uint8Array, mime: string): [number, number] {
  const view = new DataView(data.buffer, data.byteOffset, data.byteLength);
  if (mime === "image/png" && data.length >= 24
      && view.getBigUint64(0) === 0x89504e470d0a1a0an && view.getUint32(8) === 13
      && view.getUint32(12) === 0x49484452) {
    return [view.getUint32(16), view.getUint32(20)];
  }
  if (mime === "image/jpeg" && data[0] === 255 && data[1] === 216) {
    // SOF markers can follow arbitrary APP metadata. Bound the total bytes
    // inspected, then reject unsupported formats without decoding them.
    const frames = new Set([0xc0, 0xc1, 0xc2]);
    for (let i = 2; i + 4 <= data.length;) {
      if (data[i++] !== 0xff) break;
      while (data[i] === 0xff) i++;
      const marker = data[i++];
      if (marker === 0xda || marker === 0xd9 || i + 2 > data.length) break;
      const length = view.getUint16(i);
      if (length < 2 || i + length > data.length) break;
      if (frames.has(marker) && length >= 8) return [view.getUint16(i + 5), view.getUint16(i + 3)];
      i += length;
    }
  }
  throw new Error("Geçerli bir JPG veya PNG seç.");
}

async function openPhoto(file: File): Promise<ImageBitmap> {
  if (!["image/png", "image/jpeg"].includes(file.type) || !file.size || file.size > MAX_LOCAL_BYTES) {
    throw new Error("En fazla 12 MB boyutunda JPG veya PNG seç.");
  }
  const bytes = new Uint8Array(await file.slice(0, 1024 * 1024).arrayBuffer());
  const [width, height] = checkedDimensions(bytes, file.type);
  if (!width || !height || Math.max(width, height) > MAX_LOCAL_SIDE || width * height > MAX_LOCAL_PIXELS) {
    throw new Error("Fotoğrafın çözünürlüğü çok yüksek; daha küçük bir kopya seç.");
  }
  const bitmap = await createImageBitmap(file);
  if (!bitmap.width || !bitmap.height || Math.max(bitmap.width, bitmap.height) > MAX_LOCAL_SIDE
      || bitmap.width * bitmap.height > MAX_LOCAL_PIXELS) {
    bitmap.close();
    throw new Error("Fotoğrafın çözünürlüğü çok yüksek; daha küçük bir kopya seç.");
  }
  return bitmap;
}

async function encodeRegion(source: Raster, region: Region, masks: readonly Region[]): Promise<ImageDraft> {
  const { x, y, width, height } = region;
  if (![x, y, width, height].every(Number.isSafeInteger) || x < 0 || y < 0 || width < 1 || height < 1
      || x + width > source.width || y + height > source.height) {
    throw new Error("Görselin içinde geçerli bir bölge seç.");
  }
  // First copy at 1:1 with filtering disabled. Only this isolated raster is
  // scaled; the browser's resampling can never read a pixel outside the crop.
  const cropped = document.createElement("canvas");
  const canvas = document.createElement("canvas");
  try {
    cropped.width = width;
    cropped.height = height;
    const copy = cropped.getContext("2d", { alpha: false });
    const output = canvas.getContext("2d", { alpha: false });
    if (!copy || !output) throw new Error("Bu tarayıcı fotoğrafı hazırlayamadı.");
    copy.imageSmoothingEnabled = false;
    copy.fillStyle = "#fff";
    copy.fillRect(0, 0, width, height);
    copy.drawImage(source, x, y, width, height, 0, 0, width, height);
    copy.fillStyle = "#000";
    for (const mask of cropMasks(fullRegion(source), region, masks)) {
      copy.fillRect(mask.x, mask.y, mask.width, mask.height);
    }
    for (const limit of [1024, 800, 640, 512]) {
      const ratio = Math.min(1, limit / Math.max(width, height));
      canvas.width = Math.max(1, Math.round(width * ratio));
      canvas.height = Math.max(1, Math.round(height * ratio));
      output.drawImage(cropped, 0, 0, canvas.width, canvas.height);
      const png = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
      if (png?.type === "image/png" && png.size > 0 && png.size <= MAX_SEND_BYTES) {
        return { png, width: canvas.width, height: canvas.height };
      }
    }
    throw new Error("Fotoğraf gönderim sınırına sığmadı.");
  } finally {
    canvas.width = canvas.height = cropped.width = cropped.height = 0;
  }
}

function openWindowFrame(frame: ImageData): HTMLCanvasElement {
  const canvas = document.createElement("canvas");
  canvas.width = frame.width;
  canvas.height = frame.height;
  const context = canvas.getContext("2d", { alpha: false });
  if (!context) { disposeRaster(canvas); throw new Error("Yerel önizleme tuvali açılamadı."); }
  context.putImageData(frame, 0, 0);
  return canvas;
}

async function readJson(response: Response, maxBytes: number): Promise<unknown> {
  if (response.headers.get("content-type")?.split(";", 1)[0] !== "application/json" || !response.body) {
    throw new Error("Geçit beklenmeyen bir yanıt verdi.");
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  let size = 0;
  let json = "";
  try {
    while (true) {
      const { value, done } = await reader.read();
      if (done) return JSON.parse(json + decoder.decode());
      size += value.byteLength;
      if (size > maxBytes) throw new Error("Geçit beklenmeyen bir yanıt verdi.");
      json += decoder.decode(value, { stream: true });
    }
  } finally {
    void reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}

function post(path: "/chat/vision/status" | "/chat/vision/describe", key: string, image: Blob | null, signal: AbortSignal) {
  return fetch(path, {
    method: "POST",
    mode: "same-origin",
    credentials: "omit",
    cache: "no-store",
    redirect: "error",
    referrerPolicy: "no-referrer",
    headers: {
      "Authorization": "Bearer " + key,
      "Content-Type": image ? "image/png" : "application/json",
      "Accept": "application/json",
    },
    body: image ?? "{}",
    signal,
  });
}

export default function DeviceVision({ available, getKey, saveNote, noteSavingDisabled }: {
  available: boolean;
  getKey: () => string;
  saveNote: (note: VisualNote, key: string) => Promise<VisualNoteSave>;
  noteSavingDisabled: boolean;
}) {
  const [ready, setReady] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [working, setWorking] = useState(false);
  const [windowConsent, setWindowConsent] = useState(false);
  const [choosingWindow, setChoosingWindow] = useState(false);
  const [draft, setDraft] = useState<ImageDraft | null>(null);
  const [region, setRegion] = useState<Region | null>(null);
  const [bounds, setBounds] = useState<Region | null>(null);
  const [visibleDraft, setVisibleDraft] = useState<ImageDraft | null>(null);
  const [marking, setMarking] = useState(false);
  const [masks, setMasks] = useState<Region[]>([]);
  const [maskInput, setMaskInput] = useState<Region>({ x: 0, y: 0, width: 1, height: 1 });
  const maskSelection = useRef<Region[]>([]);
  const markingRef = useRef(false);
  const [notice, setNotice] = useState("");
  const [description, setDescription] = useState("");
  const current = useRef<AbortController | null>(null);
  const image = useRef<ImageDraft | null>(null);
  const windowChoice = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const raster = useRef<Raster | null>(null);
  const inputRegion = useRef<Region | null>(null);
  const sourcePreview = useRef<HTMLCanvasElement>(null);
  const preview = useRef<HTMLCanvasElement>(null);
  const drag = useRef<{ pointer: number; x: number; y: number } | null>(null);
  const sourceKey = useRef("");
  const serial = useRef(0);

  const invalidate = useCallback(() => {
    serial.current++;
    current.current?.abort();
    windowChoice.current?.abort();
    current.current = null;
    image.current = null;
    disposeRaster(raster.current);
    raster.current = null;
    inputRegion.current = null;
    maskSelection.current = [];
    markingRef.current = false;
    sourceKey.current = "";
    drag.current = null;
  }, []);
  const clear = useCallback(() => {
    invalidate();
    setPreparing(false);
    setWorking(false);
    setDraft(null);
    setVisibleDraft(null);
    setRegion(null);
    setBounds(null);
    setDescription("");
    setNotice("");
    setWindowConsent(false);
    setMasks([]);
    setMarking(false);
  }, [invalidate]);

  useEffect(() => {
    mounted.current = true;
    const pageHide = () => { clear(); setReady(false); };
    window.addEventListener("pagehide", pageHide);
    const onVisibilityChange = () => {
      if (document.hidden) { clear(); setReady(false); }
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    return () => {
      window.removeEventListener("pagehide", pageHide);
      document.removeEventListener("visibilitychange", onVisibilityChange);
      mounted.current = false;
      invalidate();
    };
  }, [invalidate, clear]);

  useEffect(() => {
    const canvas = preview.current;
    if (!draft || !canvas) return;
    let live = true;
    void createImageBitmap(draft.png).then(bitmap => {
      try {
        const context = canvas.getContext("2d");
        if (live && context) {
          context.drawImage(bitmap, 0, 0);
          setVisibleDraft(draft);
        }
      } finally { bitmap.close(); }
    }).catch(() => {
      if (live) setNotice("Gönderim önizlemesi açılamadı. Görsel gönderilmez.");
    });
    return () => {
      live = false;
      canvas.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
    };
  }, [draft]);

  useEffect(() => {
    const canvas = sourcePreview.current;
    const source = raster.current;
    if (!canvas || !source || !bounds) return;
    canvas.getContext("2d")?.drawImage(source, 0, 0, canvas.width, canvas.height);
    return () => canvas.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
  }, [bounds]);

  function adopt(source: Raster, key: string) {
    raster.current = source;
    sourceKey.current = key;
    const full = fullRegion(source);
    inputRegion.current = full;
    setBounds(full);
    setRegion(full);
  }

  function discardPreparedRegion() {
    serial.current++;
    image.current = null;
    setDraft(null);
    setVisibleDraft(null);
    setPreparing(false);
    setDescription("");
    setNotice("");
  }

  function chooseRegion(next: Region) {
    if (!raster.current || working || current.current || markingRef.current) return;
    discardPreparedRegion();
    inputRegion.current = next;
    setRegion(next);
  }

  function toggleMarking() {
    if (!bounds || !region || working || current.current) return;
    markingRef.current = !markingRef.current;
    setMarking(markingRef.current);
    drag.current = null;
    if (markingRef.current) {
      discardPreparedRegion();
      setMaskInput({ x: region.x, y: region.y, width: 1, height: 1 });
    }
  }

  function addMask(candidate: Region) {
    const selected = inputRegion.current;
    if (!selected || !markingRef.current || working || current.current
        || ![candidate.x, candidate.y, candidate.width, candidate.height,
          candidate.x + candidate.width, candidate.y + candidate.height].every(Number.isSafeInteger)) return;
    const mask = intersectPixels(candidate, selected);
    if (!mask) { setNotice("Karartma alanı seçilen bölgeyle kesişmeli."); return; }
    if (maskSelection.current.length >= MAX_VISION_REDACTIONS) {
      setNotice("En fazla sekiz karartma alanı eklenebilir.");
      return;
    }
    discardPreparedRegion();
    maskSelection.current = [...maskSelection.current, mask];
    setMasks(maskSelection.current);
  }

  function removeMask(index: number) {
    if (working || current.current) return;
    discardPreparedRegion();
    maskSelection.current = maskSelection.current.filter((_, position) => position !== index);
    setMasks(maskSelection.current);
    setNotice("Gizleme kaldırıldı. Değişikliği göndermeden önce önizlemeyi yeniden aç.");
  }

  function changeRegion(field: keyof Region, value: number) {
    const r = inputRegion.current;
    if (!r || !bounds || !Number.isSafeInteger(value)) return;
    const next = { ...r, [field]: Math.max(field === "x" || field === "y" ? 0 : 1, value) };
    next.x = Math.min(bounds.width - 1, next.x);
    next.y = Math.min(bounds.height - 1, next.y);
    next.width = Math.min(bounds.width - next.x, next.width);
    next.height = Math.min(bounds.height - next.y, next.height);
    chooseRegion(next);
  }

  async function prepareRegion() {
    const source = raster.current;
    const region = inputRegion.current;
    const key = getKey();
    if (!source || !region || !ready || current.current || markingRef.current || !KEY.test(key)
        || sourceKey.current !== key || document.hidden) return;
    const selection = ++serial.current;
    image.current = null;
    setDraft(null);
    setVisibleDraft(null);
    setPreparing(true);
    setNotice("");
    try {
      const prepared = await encodeRegion(source, region, maskSelection.current);
      if (serial.current !== selection || getKey() !== key || document.hidden) return;
      image.current = prepared;
      setDraft(prepared);
      setNotice("Gönderim önizlemesi hazır. Henüz hiçbir piksel gönderilmedi.");
    } catch (error) {
      if (serial.current === selection && getKey() === key) setNotice(error instanceof Error
        ? error.message : "Bölge hazırlanamadı.");
    } finally {
      if (serial.current === selection && getKey() === key) setPreparing(false);
    }
  }

  async function check() {
    clear();
    setReady(false);
    const key = getKey();
    if (!KEY.test(key)) { setNotice("Önce geçerli cihaz anahtarını gir."); return; }
    const controller = new AbortController();
    current.current = controller;
    setWorking(true);
    const timeout = setTimeout(() => controller.abort(), 8000);
    try {
      const response = await post("/chat/vision/status", key, null, controller.signal);
      const data = response.ok ? await readJson(response, 256) : null;
      if (current.current !== controller || getKey() !== key) return;
      if (data && typeof data === "object" && Object.keys(data).length === 1
          && "available" in data && data.available === true) {
        setReady(true);
      } else {
        setNotice(response.status === 401 ? "Cihaz anahtarı geçersiz veya iptal edilmiş."
          : "Bu kurulumda yerel görsel inceleme hazır değil.");
      }
    } catch {
      if (current.current === controller) setNotice("Yerel görsel hizmete ulaşılamadı.");
    } finally {
      clearTimeout(timeout);
      if (current.current === controller) { current.current = null; setWorking(false); }
    }
  }

  async function select(file: File | undefined) {
    const key = getKey();
    if (!file || !ready || !KEY.test(key) || document.hidden) return;
    clear();
    setPreparing(true);
    const selection = serial.current;
    try {
      const source = await openPhoto(file);
      if (serial.current !== selection || getKey() !== key || document.hidden) {
        disposeRaster(source);
        return;
      }
      adopt(source, key);
    } catch (error) {
      if (serial.current === selection) setNotice(error instanceof Error && error.name === "Error"
        ? error.message : "Fotoğraf açılamadı. Başka bir JPG veya PNG seç.");
    } finally {
      if (serial.current === selection) setPreparing(false);
    }
  }

  const supportsWindow = window.isSecureContext && window.top === window && location.pathname === "/cihaz"
    && typeof navigator.mediaDevices?.getDisplayMedia === "function";

  async function pickWindow() {
    const key = getKey();
    if (!supportsWindow || !windowConsent || !ready || windowChoice.current || current.current
        || !KEY.test(key) || document.hidden) return;
    clear();
    const controller = new AbortController();
    windowChoice.current = controller;
    setChoosingWindow(true);
    setPreparing(true);
    const selection = serial.current;
    try {
      // The chooser is invoked inside this click. Its verified window stream
      // ends inside captureWindowPreview before encoding or displaying the frame.
      const frame = await captureWindowPreview(
        options => navigator.mediaDevices.getDisplayMedia(options), controller.signal, undefined, true,
      );
      if (controller.signal.aborted || serial.current !== selection || getKey() !== key || document.hidden) return;
      adopt(openWindowFrame(frame), key);
      setNotice("Tek kare hazır. Pencere paylaşımı kapatıldı; henüz gönderilmedi.");
    } catch (error) {
      if (!controller.signal.aborted && serial.current === selection && getKey() === key) {
        setNotice(error instanceof DOMException
          ? "Pencere seçimi iptal edildi veya engellendi. İstersen bir ekran görüntüsü dosyası seç."
          : error instanceof Error ? error.message : "Pencere görüntüsü alınamadı.");
      }
    } finally {
      if (windowChoice.current === controller) {
        windowChoice.current = null;
        if (mounted.current) setChoosingWindow(false);
      }
      if (mounted.current && serial.current === selection) setPreparing(false);
    }
  }

  function downloadPreview() {
    const picked = image.current;
    const key = getKey();
    if (!mounted.current || !ready || !picked || visibleDraft !== picked || sourceKey.current !== key
        || !KEY.test(key) || document.hidden || markingRef.current || windowChoice.current || current.current) return;
    // Use the sanitized PNG that painted this preview, never the source raster.
    const url = URL.createObjectURL(picked.png);
    const link = document.createElement("a");
    link.href = url;
    link.download = "aura-gorsel-kopyasi.png";
    try {
      document.body.append(link);
      link.click();
    } finally {
      link.remove();
      window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    }
  }

  async function analyze() {
    const key = getKey();
    const picked = image.current;
    if (!ready || !picked || visibleDraft !== picked || sourceKey.current !== key || markingRef.current
        || current.current || windowChoice.current || !KEY.test(key) || document.hidden) return;
    setDescription("");
    setNotice("");
    setWorking(true);
    const controller = new AbortController();
    current.current = controller;
    const timeout = setTimeout(() => controller.abort(), 115000);
    try {
      const response = await post("/chat/vision/describe", key, picked.png, controller.signal);
      const data = response.ok ? await readJson(response, 8192) : null;
      if (current.current !== controller || getKey() !== key) return;
      if (response.status === 401) {
        clear();
        setReady(false);
        setNotice("Cihaz anahtarı geçersiz veya iptal edilmiş.");
        return;
      }
      if (!data || typeof data !== "object" || Object.keys(data).length !== 1 || !("description" in data)
          || typeof data.description !== "string" || !data.description.trim()
          || data.description.length > 2000 || data.description.includes(key)) {
        setNotice("Görsel incelenemedi. Daha net bir ürün fotoğrafı seçip yeniden dene.");
        return;
      }
      setDescription(data.description);
    } catch {
      if (current.current === controller) setNotice("Görsel açıklaması alınamadı.");
    } finally {
      clearTimeout(timeout);
      if (current.current === controller) { current.current = null; setWorking(false); }
    }
  }

  if (!available || !window.isSecureContext || window.top !== window || location.pathname !== "/cihaz") return null;
  const scale = bounds ? Math.min(1, 560 / bounds.width, 320 / bounds.height) : 1;
  return <details className="mt-5 space-y-3 rounded-lg border border-cyan-900/70 p-3" onToggle={event => {
    if (event.currentTarget.open) void check();
    else { clear(); setReady(false); }
  }}>
    <summary className="cursor-pointer font-semibold">Ürün fotoğrafını incele</summary>
    <p className="text-sm text-cyan-200/80">
      Bir ürün fotoğrafı veya ekran görüntüsü dosyası seç, kamera ile çek ya da bir uygulama penceresinden tek kare al. Önizleme bu cihazda kalır.
      Yalnızca seçip gönderim önizlemesinde gördüğün pikseller Fotoğrafı incele düğmesine bastığında
      yerel AURA’ya gönderilir; sohbete eklenmez. Göndermeden önce özel alanları geri döndürülemez biçimde karartabilirsin.
    </p>
    {!ready && !working && <button type="button" className="astral-pill" onClick={() => void check()}>Görsel hizmeti kontrol et</button>}
    {ready && <div className="grid gap-3">
      <label className="grid gap-1">JPG veya PNG seç
        <input type="file" accept="image/jpeg,image/png" disabled={working || choosingWindow} onChange={event => {
          void select(event.currentTarget.files?.[0]); event.currentTarget.value = "";
        }} />
      </label>
      <label className="grid gap-1">Kamerayla fotoğraf çek
        <input type="file" accept="image/jpeg,image/png" capture="environment" disabled={working || choosingWindow} onChange={event => {
          void select(event.currentTarget.files?.[0]); event.currentTarget.value = "";
        }} />
      </label>
      {supportsWindow ? <div className="space-y-2 rounded border border-cyan-900/70 p-3">
        <p className="text-sm text-cyan-200/80">Yalnız paylaşmak istediğin ürünü içeren bir uygulama penceresi seç.
          Özel bilgi içeren pencereleri seçme. Tüm ekran, tarayıcı sekmesi ve ses kabul edilmez.</p>
        <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={windowConsent} disabled={working || preparing || choosingWindow}
            onChange={event => setWindowConsent(event.currentTarget.checked)} />
          Seçeceğim uygulama penceresinden tek kare alınmasına izin veriyorum.
        </label>
        <button type="button" className="astral-pill" disabled={!windowConsent || working || preparing || choosingWindow}
          onClick={() => void pickWindow()}>Pencereyi seç ve tek kare al</button>
        {choosingWindow && <p className="text-sm">Pencere seçimi tamamlanana kadar ikinci bir seçim açılamaz.</p>}
      </div> : <p className="text-sm text-cyan-200/80">Pencere seçimi desteklenmiyor. Kaydettiğin JPG veya PNG ekran görüntüsünü yukarıdan açabilirsin.</p>}
      {bounds && region && <fieldset className="space-y-2" disabled={working}>
        <legend className="font-semibold">İncelenecek bölgeyi seç</legend>
        <p className="text-sm">{marking ? "Karartılacak alanı görsel üzerinde sürükle veya aşağıdan piksel değerlerini gir." : "Görselde sürükle veya piksel değerlerini gir. Dışarıda kalan kısım gönderilmez."}</p>
        <div className="relative w-fit max-w-full overflow-hidden">
          <canvas ref={sourcePreview} width={Math.max(1, Math.round(bounds.width * scale))}
            height={Math.max(1, Math.round(bounds.height * scale))} role="img"
            aria-label="Bölge seçimi için yerel kaynak görsel"
            className="block h-auto max-w-full cursor-crosshair touch-none"
            onPointerDown={event => {
              if (working || !event.isPrimary || event.button !== 0) return;
              const box = event.currentTarget.getBoundingClientRect();
              drag.current = {
                pointer: event.pointerId, x: (event.clientX - box.left) / box.width,
                y: (event.clientY - box.top) / box.height,
              };
              event.currentTarget.setPointerCapture(event.pointerId);
            }}
            onPointerCancel={() => { drag.current = null; }}
            onPointerUp={event => {
              const start = drag.current;
              drag.current = null;
              if (!start || start.pointer !== event.pointerId) return;
              const box = event.currentTarget.getBoundingClientRect();
              const x2 = (event.clientX - box.left) / box.width;
              const y2 = (event.clientY - box.top) / box.height;
              if (Math.abs(x2 - start.x) * box.width < 3 || Math.abs(y2 - start.y) * box.height < 3) return;
              const x = Math.max(0, Math.min(bounds.width - 1, Math.floor(Math.min(start.x, x2) * bounds.width)));
              const y = Math.max(0, Math.min(bounds.height - 1, Math.floor(Math.min(start.y, y2) * bounds.height)));
              const picked = {
                x, y,
                width: Math.min(bounds.width, Math.ceil(Math.max(start.x, x2) * bounds.width)) - x,
                height: Math.min(bounds.height, Math.ceil(Math.max(start.y, y2) * bounds.height)) - y,
              };
              if (markingRef.current) addMask(picked);
              else chooseRegion(picked);
            }} />
          <div aria-hidden="true" className="pointer-events-none absolute box-border border-2 border-cyan-400 shadow-[0_0_0_1000px_rgba(0,0,0,0.46)]"
            style={{ left: `${100 * region.x / bounds.width}%`, top: `${100 * region.y / bounds.height}%`,
              width: `${100 * region.width / bounds.width}%`, height: `${100 * region.height / bounds.height}%` }} />
          {masks.map(({ x, y, width, height }, index) => <div key={index} aria-hidden="true"
            className="pointer-events-none absolute bg-black"
            style={{ left: `${100 * x / bounds.width}%`, top: `${100 * y / bounds.height}%`,
              width: `${100 * width / bounds.width}%`, height: `${100 * height / bounds.height}%` }} />)}
        </div>
        <div className="flex flex-wrap gap-2">
          {(Object.keys(REGION_LABELS) as (keyof Region)[]).map(field => <label key={field} className="grid gap-1 text-sm">
            {REGION_LABELS[field]} (px)
            <input type="number" inputMode="numeric" min={field === "x" || field === "y" ? 0 : 1}
              max={{ x: bounds.width - 1, y: bounds.height - 1, width: bounds.width - region.x, height: bounds.height - region.y }[field]}
              className="w-24 rounded bg-slate-950 p-1" value={region[field]} disabled={marking}
              onChange={event => changeRegion(field, event.currentTarget.valueAsNumber)} />
          </label>)}
        </div>
        <div className="flex flex-wrap gap-2">
          <button type="button" className="astral-pill" disabled={marking} onClick={() => chooseRegion(bounds)}>Tüm kareyi seç</button>
          <button type="button" className="astral-pill" disabled={preparing || marking}
            onClick={() => void prepareRegion()}>Bölgeyi önizle</button>
          <button type="button" className="astral-pill" aria-pressed={marking}
            onClick={toggleMarking}>{marking ? "Gizleme düzenlemesini bitir" : "Özel alanları karart"}</button>
        </div>
        {marking && <section aria-label="Karartma alanı" className="space-y-2">
          <p className="text-sm">En fazla sekiz alan ekle. Karartmalar yalnız gönderilecek kopyaya uygulanır.</p>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(REGION_LABELS) as (keyof Region)[]).map(field => <label key={field} className="grid gap-1 text-sm">
              Karartma: {REGION_LABELS[field]} (px)
              <input type="number" inputMode="numeric" min={field === "x" || field === "y" ? 0 : 1}
                className="w-24 rounded bg-slate-950 p-1" value={maskInput[field]}
                onChange={event => {
                  const value = event.currentTarget.valueAsNumber;
                  if (Number.isSafeInteger(value)) setMaskInput(previous => ({ ...previous, [field]: value }));
                }} />
            </label>)}
          </div>
          <button type="button" className="astral-pill" disabled={masks.length >= MAX_VISION_REDACTIONS}
            onClick={() => addMask(maskInput)}>Karartma alanı ekle</button>
        </section>}
        {masks.length > 0 && <ul aria-label="Karartılan alanlar" className="space-y-1">
          {masks.map((mask, index) => <li key={index} className="text-sm">
            {mask.x}, {mask.y} konumunda {mask.width} × {mask.height} piksel
            <button type="button" className="astral-pill ml-2" onClick={() => removeMask(index)}>
              {index + 1}. karartmayı kaldır</button>
          </li>)}
        </ul>}
      </fieldset>}
      {draft && <figure className="space-y-2">
        <canvas ref={preview} width={draft.width} height={draft.height} role="img"
          aria-label="Gönderilecek piksellerin yerel önizlemesi"
          className="block h-auto max-h-64 w-full max-w-[560px] rounded border border-cyan-900/70 object-contain" />
        <figcaption className="text-sm text-cyan-200/80">{draft.width} × {draft.height} piksel · Gönderilecek veya indirilecek bölgenin gerçek piksel boyutu</figcaption>
      </figure>}
      <div className="flex flex-wrap gap-2">
        <button type="button" className="astral-pill"
          disabled={!draft || visibleDraft !== draft || preparing || choosingWindow || marking || working}
          onClick={event => { if (event.nativeEvent.isTrusted) downloadPreview(); }}>Önizlemeyi PNG olarak indir</button>
        {working
          ? <button type="button" className="astral-pill" onClick={clear}>İncelemeyi durdur</button>
          : <button type="button" className="astral-pill" disabled={!draft || visibleDraft !== draft || preparing || choosingWindow || marking}
              onClick={() => void analyze()}>Fotoğrafı incele</button>}
        {(bounds || preparing || choosingWindow) && <button type="button" className="astral-pill" onClick={clear}>
          {choosingWindow ? "Pencere önizlemesini iptal et" : "Fotoğrafı kaldır"}</button>}
      </div>
    </div>}
    {description && <section aria-label="Yerel görsel açıklama" aria-live="polite">
      <h2 className="font-semibold">Görsel açıklama</h2>
      <p className="whitespace-pre-wrap break-words">{description}</p>
      <VisualNoteReview key={serial.current} description={description} getKey={getKey}
        disabled={noteSavingDisabled} save={saveNote} />
    </section>}
    <p role="status" className="text-sm text-cyan-200">{preparing ? "Önizleme hazırlanıyor." : notice}</p>
  </details>;
}
