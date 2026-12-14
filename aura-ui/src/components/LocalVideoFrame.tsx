import { useEffect, useRef, useState } from "react";
import { fitWindowFrame } from "../vision/localWindowPreview";

import LocalVideoFrameProduct from "./LocalVideoFrameProduct";
import { acceptLocalVideoFile } from "../vision/localVideoFile";
const MAX_SECONDS = 20 * 60;
const WAIT_MS = 5000;
type Source = { element: HTMLVideoElement; url: string; abort: AbortController };
type Frame = { blob: Blob; second: number; width: number; height: number };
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
  const active = useRef<Source | null>(null);
  const generation = useRef(0);
  const fileInput = useRef<HTMLInputElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const saving = useRef(false);
  const [open, setOpen] = useState(false);
  const [seconds, setSeconds] = useState<number>();
  const [position, setPosition] = useState("0");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [frame, setFrame] = useState<Frame>();

  function reset() {
    generation.current += 1;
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

  const requested = Number(position);
  const valid = position.trim() !== "" && Number.isFinite(requested)
    && seconds !== undefined && requested >= 0 && requested < seconds;

  async function preview() {
    const source = active.current;
    const target = canvas.current;
    if (!source || !target || !valid || busy || saving.current || document.visibilityState !== "visible") return;
    saving.current = true;
    const current = generation.current;
    setBusy(true);
    setFrame(undefined);
    setError("");
    try {
      const { element } = source;
      if (element.seeking || Math.abs(element.currentTime - requested) > 0.000001) {
        await waitForVideo(source, "seeked", () => { element.currentTime = requested; });
      }
      if (generation.current !== current || element.readyState < 2) return;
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
          Saniye (0–{timeLabel.format(seconds)})
          <input type="number" min={0} max={seconds} step={0.001} value={position} disabled={busy}
            onChange={event => {
              setPosition(event.currentTarget.value);
              if (canvas.current) canvas.current.width = canvas.current.height = 0;
              setFrame(undefined);
              setError("");
            }} />
        </label>
        <button className="astral-pill" type="button" disabled={!valid || busy}
          onClick={event => { if (event.nativeEvent.isTrusted) void preview(); }}>Kareyi önizle</button>
      </div>}
      {busy && <p role="status">Yerel video hazırlanıyor…</p>}
      {error && <p role="alert">{error}</p>}
      <canvas ref={canvas} hidden={!frame} role="img" aria-label="Seçilen video karesi"
        className="h-auto max-w-full rounded border border-slate-700" />
      {frame && <>
        <p>{timeLabel.format(frame.second)} sn · {frame.width} × {frame.height}</p>
        <button className="astral-pill" type="button" onClick={event => {
          if (!event.nativeEvent.isTrusted || document.visibilityState !== "visible") return;
          const url = URL.createObjectURL(frame.blob);
          const link = document.createElement("a");
          link.href = url;
          link.download = "aura-video-karesi.png";
          try { document.body.append(link); link.click(); }
          finally { link.remove(); window.setTimeout(() => URL.revokeObjectURL(url), 1000); }
        }}>Önizlenen kareyi PNG indir</button>
        <LocalVideoFrameProduct blob={frame.blob} />
      </>}
      <button className="astral-pill" type="button" onClick={event => {
        if (event.nativeEvent.isTrusted) reset();
      }}>Videoyu ve kareyi temizle</button>
    </>}
  </section>;
}
