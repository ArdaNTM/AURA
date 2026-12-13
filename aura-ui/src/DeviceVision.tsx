import { useCallback, useEffect, useRef, useState } from "react";
import { captureWindowPreview } from "./vision/localWindowPreview";

const MAX_LOCAL_BYTES = 12 * 1024 * 1024;
const MAX_SEND_BYTES = 2 * 1024 * 1024;
const MAX_LOCAL_SIDE = 8192;
const MAX_LOCAL_PIXELS = 24 * 1024 * 1024;
const KEY = /^aura-web-[A-Za-z0-9_-]{43}$/;
type ImageDraft = { png: Blob; width: number; height: number };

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

async function draftPng(file: File): Promise<ImageDraft> {
  if (!["image/png", "image/jpeg"].includes(file.type) || !file.size || file.size > MAX_LOCAL_BYTES) {
    throw new Error("En fazla 12 MB boyutunda JPG veya PNG seç.");
  }
  const bytes = new Uint8Array(await file.slice(0, 1024 * 1024).arrayBuffer());
  const [width, height] = checkedDimensions(bytes, file.type);
  if (!width || !height || Math.max(width, height) > MAX_LOCAL_SIDE || width * height > MAX_LOCAL_PIXELS) {
    throw new Error("Fotoğrafın çözünürlüğü çok yüksek; daha küçük bir kopya seç.");
  }
  const bitmap = await createImageBitmap(file);
  try {
    return await encodePng(bitmap, bitmap.width, bitmap.height);
  } finally {
    bitmap.close();
  }
}

async function encodePng(source: CanvasImageSource, width: number, height: number): Promise<ImageDraft> {
  const canvas = document.createElement("canvas");
  try {
    const context = canvas.getContext("2d", { alpha: false });
    if (!context) throw new Error("Bu tarayıcı fotoğrafı hazırlayamadı.");
    for (const limit of [1024, 800, 640, 512]) {
      const ratio = Math.min(1, limit / Math.max(width, height));
      canvas.width = Math.max(1, Math.round(width * ratio));
      canvas.height = Math.max(1, Math.round(height * ratio));
      context.fillStyle = "#fff";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(source, 0, 0, canvas.width, canvas.height);
      // A fresh raster copy, not the original file, is the only uploadable object.
      const png = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
      if (png?.type === "image/png" && png.size > 0 && png.size <= MAX_SEND_BYTES) {
        return { png, width: canvas.width, height: canvas.height };
      }
    }
    throw new Error("Fotoğraf gönderim sınırına sığmadı.");
  } finally {
    canvas.width = canvas.height = 0;
  }
}

async function draftWindowFrame(frame: ImageData): Promise<ImageDraft> {
  const canvas = document.createElement("canvas");
  try {
    canvas.width = frame.width;
    canvas.height = frame.height;
    const context = canvas.getContext("2d", { alpha: false });
    if (!context) throw new Error("Yerel önizleme tuvali açılamadı.");
    context.putImageData(frame, 0, 0);
    return await encodePng(canvas, frame.width, frame.height);
  } finally {
    canvas.width = canvas.height = 0;
  }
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

export default function DeviceVision({ available, getKey }: { available: boolean; getKey: () => string }) {
  const [ready, setReady] = useState(false);
  const [preparing, setPreparing] = useState(false);
  const [working, setWorking] = useState(false);
  const [windowConsent, setWindowConsent] = useState(false);
  const [choosingWindow, setChoosingWindow] = useState(false);
  const [draft, setDraft] = useState<ImageDraft | null>(null);
  const [notice, setNotice] = useState("");
  const [description, setDescription] = useState("");
  const current = useRef<AbortController | null>(null);
  const image = useRef<ImageDraft | null>(null);
  const windowChoice = useRef<AbortController | null>(null);
  const mounted = useRef(false);
  const preview = useRef<HTMLCanvasElement>(null);
  const serial = useRef(0);

  const invalidate = useCallback(() => {
    serial.current++;
    current.current?.abort();
    windowChoice.current?.abort();
    current.current = null;
    image.current = null;
  }, []);
  const clear = useCallback(() => {
    invalidate();
    setPreparing(false);
    setWorking(false);
    setDraft(null);
    setDescription("");
    setNotice("");
    setWindowConsent(false);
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
        if (live) canvas.getContext("2d")?.drawImage(bitmap, 0, 0);
      } finally { bitmap.close(); }
    }).catch(() => undefined);
    return () => {
      live = false;
      canvas.getContext("2d")?.clearRect(0, 0, canvas.width, canvas.height);
    };
  }, [draft]);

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
    if (!file || !ready || !KEY.test(getKey())) return;
    clear();
    setPreparing(true);
    const selection = serial.current;
    try {
      const prepared = await draftPng(file);
      if (serial.current !== selection) return;
      image.current = prepared;
      setDraft(image.current);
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
        options => navigator.mediaDevices.getDisplayMedia(options), controller.signal,
      );
      if (controller.signal.aborted || serial.current !== selection || getKey() !== key || document.hidden) return;
      const prepared = await draftWindowFrame(frame);
      if (controller.signal.aborted || serial.current !== selection || getKey() !== key || document.hidden) return;
      image.current = prepared;
      setDraft(prepared);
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

  async function analyze() {
    const key = getKey();
    const picked = image.current;
    if (!ready || !picked || current.current || windowChoice.current || !KEY.test(key) || document.hidden) return;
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
  return <details className="mt-5 space-y-3 rounded-lg border border-cyan-900/70 p-3" onToggle={event => {
    if (event.currentTarget.open) void check();
    else { clear(); setReady(false); }
  }}>
    <summary className="cursor-pointer font-semibold">Ürün fotoğrafını incele</summary>
    <p className="text-sm text-cyan-200/80">
      Bir ürün fotoğrafı veya ekran görüntüsü dosyası seç, kamera ile çek ya da bir uygulama penceresinden tek kare al. Önizleme bu cihazda kalır.
      Fotoğraf yalnızca Fotoğrafı incele düğmesine bastığında yerel AURA’ya gönderilir; sohbete eklenmez.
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
      {draft && <figure className="space-y-2">
        <canvas ref={preview} width={draft.width} height={draft.height} role="img"
          aria-label="Seçilen ürün fotoğrafının yerel önizlemesi"
          className="max-h-64 max-w-full rounded border border-cyan-900/70 object-contain" />
        <figcaption className="text-sm text-cyan-200/80">{draft.width} × {draft.height} piksel · Yalnızca seçtiğin kare</figcaption>
      </figure>}
      <div className="flex flex-wrap gap-2">
        {working
          ? <button type="button" className="astral-pill" onClick={clear}>İncelemeyi durdur</button>
          : <button type="button" className="astral-pill" disabled={!draft || preparing || choosingWindow}
              onClick={() => void analyze()}>Fotoğrafı incele</button>}
        {(draft || preparing || choosingWindow) && <button type="button" className="astral-pill" onClick={clear}>
          {choosingWindow ? "Pencere önizlemesini iptal et" : "Fotoğrafı kaldır"}</button>}
      </div>
    </div>}
    {description && <section aria-label="Yerel görsel açıklama" aria-live="polite">
      <h2 className="font-semibold">Görsel açıklama</h2>
      <p className="whitespace-pre-wrap break-words">{description}</p>
    </section>}
    <p role="status" className="text-sm text-cyan-200">{preparing ? "Önizleme hazırlanıyor." : notice}</p>
  </details>;
}
