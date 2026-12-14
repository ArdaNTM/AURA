import { useEffect, useId, useRef, useState } from "react";
import { fitWindowFrame } from "../vision/localWindowPreview";

import LocalVideoFrameProduct from "./LocalVideoFrameProduct";
import { acceptLocalVideoFile, localFrameDownloadName, parseLocalFrameTime, stepLocalFrameTime } from "../vision/localVideoFile";
const MAX_SECONDS = 20 * 60;
const WAIT_MS = 5000;
type Source = { element: HTMLVideoElement; url: string; abort: AbortController };
type Frame = { blob: Blob; second: number; width: number; height: number };
type ReferenceFrame = Omit<Frame, "blob"> & { url: string };
const timeLabel = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 3 });

function waitForVideo(source: Source, event: "loadeddata" | "seeked", action: () => void) {
  return new Promise<void>((resolve, reject) => {
    const { element, abort: { signal } } = source;
    const finish = (error?: unknown) => {
      clearTimeout(timer);
      element.removeEventListener(event, complete);
      element.removeEventListener("error", failure);
      signal.removeEventListener("abort", cancelled);
      if (error === undefined) resolve(); else reject(error);
    };
    const complete = () => finish();
    const failure = () => finish(new Error("Tarayıcı bu video biçimini okuyamadı."));
    const cancelled = () => finish(new DOMException("İptal edildi", "AbortError"));
    const timer = window.setTimeout(
      () => finish(new Error("Video karesi zamanında hazırlanamadı.")), WAIT_MS,
    );
    element.addEventListener(event, complete, { once: true });
    element.addEventListener("error", failure, { once: true });
    signal.addEventListener("abort", cancelled, { once: true });
    if (signal.aborted) { cancelled(); return; }
    try { action(); } catch (error) { finish(error); }
  });
}

function release(source: Source | null) {
  if (!source) return;
  source.abort.abort();
  source.element.pause();
  source.element.removeAttribute("src");
  source.element.load();
  URL.revokeObjectURL(source.url);
}

function png(canvas: HTMLCanvasElement) {
  return new Promise<Blob>((resolve, reject) => {
    canvas.toBlob(blob => blob
      ? resolve(blob) : reject(new Error("Video karesi PNG’ye dönüştürülemedi.")), "image/png");
  });
}


export default function LocalVideoFrame() {
  const timeHelp = useId();
  const active = useRef<Source | null>(null);
  const generation = useRef(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const saving = useRef(false);
  const referenceUrl = useRef<string | null>(null);
  const referenceImage = useRef<HTMLImageElement>(null);
  const [open, setOpen] = useState(false);
  const [seconds, setSeconds] = useState<number>();
  const [position, setPosition] = useState("0");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [frame, setFrame] = useState<Frame>();
  const [reference, setReference] = useState<ReferenceFrame>();

  function releaseReferenceUrl() {
    if (referenceUrl.current) URL.revokeObjectURL(referenceUrl.current);
    referenceUrl.current = null;
  }

  function clearReference() {
    releaseReferenceUrl();
    setReference(undefined);
  }

  function pinReference() {
    if (!frame || busy || document.visibilityState !== "visible") return;
    const url = URL.createObjectURL(frame.blob);
    releaseReferenceUrl();
    referenceUrl.current = url;
    setReference({ url, second: frame.second, width: frame.width, height: frame.height });
  }

  function downloadComparison() {
    const left = referenceImage.current;
    const right = canvas.current;
    if (!reference || !frame || !left || !right || busy || document.visibilityState !== "visible") return;
    if (!left.complete || !left.naturalWidth || left.src !== reference.url
      || right.width !== frame.width || right.height !== frame.height) {
      setError("Karşılaştırma henüz hazır değil. Kareleri tekrar önizle.");
      return;
    }
    const sheet = document.createElement("canvas");
    const scale = Math.min(1, 960 / Math.max(reference.width, reference.height, frame.width, frame.height));
    const fit = (value: number) => Math.max(1, Math.round(value * scale));
    const leftWidth = fit(reference.width), rightWidth = fit(frame.width);
    const gap = 8, caption = 28, leftPanel = Math.max(leftWidth, 170), rightPanel = Math.max(rightWidth, 170);
    sheet.width = leftPanel + gap + rightPanel;
    sheet.height = caption + Math.max(fit(reference.height), fit(frame.height));
    const link = document.createElement("a");
    try {
      const ctx = sheet.getContext("2d", { alpha: false });
      if (!ctx) throw new Error();
      ctx.fillStyle = "#182033";
      ctx.fillRect(0, 0, sheet.width, sheet.height);
      ctx.drawImage(left, 0, caption, leftWidth, fit(reference.height));
      ctx.drawImage(right, leftPanel + gap, caption, rightWidth, fit(frame.height));
      ctx.fillStyle = "#fff";
      ctx.font = "14px sans-serif";
      ctx.fillText(`Referans · ${timeLabel.format(reference.second)} sn`, 6, 19, leftPanel - 12);
      ctx.fillText(`Seçilen · ${timeLabel.format(frame.second)} sn`, leftPanel + gap + 6, 19, rightPanel - 12);
      const data = sheet.toDataURL("image/png");
      if (!data.startsWith("data:image/png;base64,")) throw new Error();
      link.href = data;
      link.download = "aura-video-kare-karsilastirmasi.png";
      document.body.append(link);
      link.click();
      setError("");
    } catch { setError("Karşılaştırma PNG olarak indirilemedi."); }
    finally { link.remove(); sheet.width = sheet.height = 0; }
  }

  function reset() {
    generation.current += 1;
    clearReference();
    release(active.current);
    active.current = null;
    if (fileInput.current) fileInput.current.value = "";
    if (canvas.current) canvas.current.width = canvas.current.height = 0;
    setSeconds(undefined);
    setPosition("0");
    setFrame(undefined);
    setBusy(false);
    setError("");
  }

  useEffect(() => {
    const onVisibility = () => { if (document.visibilityState !== "visible") reset(); };
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      generation.current += 1;
      releaseReferenceUrl();
      release(active.current);
      active.current = null;
    };
  }, []);

  async function pick(file: File | undefined) {
    reset();
    if (!file || document.visibilityState !== "visible") return;
    const current = generation.current;
    setBusy(true);
    try {
      if (!await acceptLocalVideoFile(file)) throw new Error("128 MiB’ı aşmayan yerel MP4 veya WebM dosyası seç.");
      if (generation.current !== current) return;
      const element = document.createElement("video");
      element.muted = true;
      element.playsInline = true;
      element.preload = "auto";
      const source = { element, url: URL.createObjectURL(file), abort: new AbortController() };
      active.current = source;
      await waitForVideo(source, "loadeddata", () => { element.src = source.url; element.load(); });
      if (generation.current !== current) return;
      fitWindowFrame(element.videoWidth, element.videoHeight, true);
      if (!Number.isFinite(element.duration) || element.duration <= 0 || element.duration > MAX_SECONDS) {
        throw new Error("Sonlu ve en fazla 20 dakikalık bir video seç.");
      }
      setSeconds(element.duration);
    } catch (e) {
      if (generation.current !== current) return;
      release(active.current);
      active.current = null;
      setError(e instanceof Error ? e.message : "Yerel video açılamadı.");
    } finally { if (generation.current === current) setBusy(false); }
  }

  const requested = parseLocalFrameTime(position);
  const valid = requested !== undefined && seconds !== undefined && requested < seconds;
  const timeInvalid = position.trim() !== "" && !valid;

  const step = (direction: -1 | 1) => frame && seconds !== undefined
    ? stepLocalFrameTime(frame.second, seconds, direction) : undefined;
  const previous = step(-1);
  const next = step(1);


  async function preview(second = requested) {
    const source = active.current;
    const target = canvas.current;
    if (!source || !target || second === undefined || seconds === undefined || second < 0 || second >= seconds || busy || saving.current || document.visibilityState !== "visible") return;
    saving.current = true;
    const current = generation.current;
    setBusy(true);
    setFrame(undefined);
    setError("");
    try {
      const { element } = source;
      if (element.seeking || Math.abs(element.currentTime - second) > 0.000001) {
        await waitForVideo(source, "seeked", () => { element.currentTime = second; });
      }
      if (generation.current !== current) return;
      if (element.readyState < 2) throw new Error("Seçilen saniyedeki kare okunamadı. Yakın bir saniye seçip tekrar dene.");
      const { width, height } = fitWindowFrame(element.videoWidth, element.videoHeight, true);
      target.width = width;
      target.height = height;
      const context = target.getContext("2d", { alpha: false });
      if (!context) throw new Error("Yerel kare önizlemesi açılamadı.");
      context.drawImage(element, 0, 0, width, height);
      const blob = await png(target);
      if (generation.current === current) setFrame({ blob, second: element.currentTime, width, height });
    } catch (e) {
      if (generation.current === current) setError(e instanceof Error ? e.message : "Kare okunamadı.");
    } finally {
      saving.current = false;
      if (generation.current === current) setBusy(false);
    }
  }

  return <section className="space-y-2" aria-label="Yerel video karesi">
    <button className="astral-pill" type="button" aria-expanded={open} onClick={event => {
      if (!event.nativeEvent.isTrusted) return;
      if (open) reset();
      setOpen(!open);
    }}>{open ? "Video aracını kapat" : "Yerel videodan kare al"}</button>
    {open && <>
      <p>MP4 veya WebM’den tek kare seç. Video oynatılmaz; görüntü cihazında kalır.</p>
      <label className="grid gap-1">
        Yerel video dosyası
        <input ref={fileInput} type="file" accept="video/mp4,video/webm,.mp4,.webm" onChange={event => {
          if (event.nativeEvent.isTrusted) void pick(event.currentTarget.files?.[0]);
        }} />
      </label>
      {seconds !== undefined && <div className="space-y-2">
        <label className="grid gap-1">
          Kare zamanı (0–{timeLabel.format(seconds)} sn)
          <input type="text" maxLength={12} value={position} disabled={busy} autoComplete="off"
            aria-invalid={timeInvalid || undefined} aria-describedby={timeHelp}
            onKeyDown={event => {
              if (event.key !== "Enter" || event.repeat || !event.nativeEvent.isTrusted
                || event.nativeEvent.isComposing) return;
              event.preventDefault();
              void preview();
            }}
            onChange={event => {
              setPosition(event.currentTarget.value);
              if (canvas.current) canvas.current.width = canvas.current.height = 0;
              setFrame(undefined);
              setError("");
            }} />
        </label>
        <p id={timeHelp} aria-live="polite">
          {timeInvalid
            ? "Video süresi içinde bir zaman gir. Örnek: 1,25 veya 0:01,250."
            : "Saniye veya dakika:saniye yazabilirsin. Örnek: 1,25 veya 0:01,250. Önizlemek için Enter’a bas."}
        </p>
        <button className="astral-pill" type="button" disabled={!valid || busy}
          onClick={event => { if (event.nativeEvent.isTrusted) void preview(); }}>Kareyi önizle</button>
      </div>}
      {seconds !== undefined && <div role="group" aria-label="Video zamanında küçük adımlar">
        <button className="astral-pill" type="button" disabled={busy || previous === undefined}
          onClick={event => {
            if (!event.nativeEvent.isTrusted || previous === undefined || document.visibilityState !== "visible") return;
            setPosition(timeLabel.format(previous).replace(/\./g, ""));
            void preview(previous);
          }}>0,25 sn geri önizle</button>
        <button className="astral-pill" type="button" disabled={busy || next === undefined}
          onClick={event => {
            if (!event.nativeEvent.isTrusted || next === undefined || document.visibilityState !== "visible") return;
            setPosition(timeLabel.format(next).replace(/\./g, ""));
            void preview(next);
          }}>0,25 sn ileri önizle</button>
      </div>}
      {busy && <p role="status">Yerel video hazırlanıyor…</p>}
      {error && <p role="alert">{error}</p>}
      <div role="group" aria-label="Yerel kare karşılaştırması"
        className={reference ? "grid grid-cols-1 gap-2 sm:grid-cols-2" : "space-y-2"}>
        {reference && <figure className="min-w-0">
          <img ref={referenceImage} src={reference.url} alt="Sabitlenen video karesi" className="h-auto max-w-full rounded border border-slate-700" />
          <figcaption>Referans · {timeLabel.format(reference.second)} sn · {reference.width} × {reference.height}</figcaption>
        </figure>}
        <figure className="min-w-0" hidden={!frame}>
          <canvas ref={canvas} hidden={!frame} role="img" aria-label="Seçilen video karesi"
            className="h-auto max-w-full rounded border border-slate-700" />
          {frame && <figcaption>Seçilen kare · {timeLabel.format(frame.second)} sn · {frame.width} × {frame.height}</figcaption>}
        </figure>
        {reference && !frame && <p role="status">Karşılaştırmak için başka bir zamanı önizle.</p>}
      </div>
      {reference && <>
        <button className="astral-pill" type="button" disabled={busy || frame?.second === reference.second}
          onClick={event => {
            if (!event.nativeEvent.isTrusted || busy || saving.current || document.visibilityState !== "visible") return;
            setPosition(timeLabel.format(reference.second).replace(/\./g, ""));
            void preview(reference.second);
          }}>Referans zamanını yeniden önizle</button>
        <button className="astral-pill" type="button" onClick={event => {
          if (event.nativeEvent.isTrusted) clearReference();
        }}>Referansı temizle</button>
      </>}
      {frame && <>
        <button className="astral-pill" type="button" disabled={busy} onClick={event => {
          if (event.nativeEvent.isTrusted) pinReference();
        }}>{reference ? "Referansı bu kareyle değiştir" : "Kareyi referans olarak sabitle"}</button>
        <button className="astral-pill" type="button" onClick={event => {
          if (!event.nativeEvent.isTrusted || document.visibilityState !== "visible") return;
          const url = URL.createObjectURL(frame.blob);
          const link = document.createElement("a");
          link.href = url;
          link.download = localFrameDownloadName(frame.second, frame.width, frame.height);
          try { document.body.append(link); link.click(); }
          finally { link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
        }}>Önizlenen kareyi PNG indir</button>
        {reference && <button className="astral-pill" type="button" disabled={busy} onClick={event => {
          if (event.nativeEvent.isTrusted) downloadComparison();
        }}>Karşılaştırmayı PNG indir</button>}
        <LocalVideoFrameProduct blob={frame.blob} />
      </>}
      <button className="astral-pill" type="button" onClick={event => {
        if (event.nativeEvent.isTrusted) reset();
      }}>Videoyu ve kareyi temizle</button>
    </>}
  </section>;
}
