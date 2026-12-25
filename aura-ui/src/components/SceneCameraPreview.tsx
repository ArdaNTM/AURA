import { readSelectedLocalPng } from "../api/client";
import SelectedFrameObjects from "./SelectedFrameObjects";
import { allowSceneCameraOcr, readSceneCameraFrame } from "../spatial/sceneCameraOcr";
import { useEffect, useRef, useState } from "react";
import { openLocalHandInference } from "../spatial/localHandInference";
import { createOfflineSceneHandSession } from "../spatial/offlineSceneHandSession";
import { createLiveSceneGrab, createLiveSceneZoom, sampleGestureFrame, type LocalRgbFrame } from "../spatial/liveSceneHand";
import { safeSceneGesture, safeSceneZoom } from "../spatial/sceneGestureBoundary";
import type { HandPreview } from "../spatial/sceneHandPreview";

import { allowLocalSceneCamera, claimLocalCameraPreview, createSceneCameraSession, sceneCameraVisible, type CameraPreviewState } from "../spatial/sceneCameraSession";

export default function SceneCameraPreview({ onGesture, onZoom, reportPointer = false, onTrackingStop }: {
  onGesture?: (change: HandPreview) => void;
  onZoom?: (cameraDelta: number) => void;
  reportPointer?: boolean;
  onTrackingStop?: () => void;
}) {
  const [state, setState] = useState<CameraPreviewState>("off");
  const [ready, setReady] = useState(false);
  const [reading, setReading] = useState(false);
  const [ocrMessage, setOcrMessage] = useState("");
  const [ocrText, setOcrText] = useState("");
  const [language, setLanguage] = useState<"eng" | "tur" | "eng+tur">("tur");
  const pendingOcr = useRef<AbortController | null>(null);
  const tracking = useRef<AbortController | null>(null);
  const [gesture, setGesture] = useState<"off" | "starting" | "live" | "unavailable">("off");
  const [gestureMode, setGestureMode] = useState<"grab" | "zoom">("grab");
  const callback = useRef(onGesture);
  const zoomCallback = useRef(onZoom);
  const trackingStop = useRef(onTrackingStop);
  useEffect(() => { callback.current = onGesture; zoomCallback.current = onZoom; trackingStop.current = onTrackingStop; }, [onGesture, onZoom, onTrackingStop]);
  const ref = useRef<HTMLVideoElement>(null);
  const panel = useRef<HTMLElement>(null);
  const visible = () => sceneCameraVisible(panel.current, document.visibilityState);
  const lifecycle = useRef<ReturnType<typeof createSceneCameraSession> | null>(null);
  const local = allowLocalSceneCamera(window.location.origin, window.top === window, window.isSecureContext)
    && typeof navigator.mediaDevices?.getUserMedia === "function";
  const localOcr = allowSceneCameraOcr(window.location, window.top === window, window.isSecureContext);
  function cancelOcr() {
    pendingOcr.current?.abort();
    pendingOcr.current = null;
  }
  useEffect(() => {
    if (!local) return;
    let mounted = true;
    const element = ref.current;
    const controller = createSceneCameraSession({
      allowed: () => mounted && visible(),
      claim: claimLocalCameraPreview,
      request: constraints => navigator.mediaDevices.getUserMedia(constraints),
      publish: (next, stream) => {
        if (element) element.srcObject = stream;
        if (next !== "live") cancelOcr();
        if (next !== "live") stopTracking();
        if (mounted) {
          setState(next);
          if (next !== "live") {
            setReady(false);
            setReading(false);
            setGesture("off");
            setOcrMessage("");
            setOcrText("");
          }
        }
      },
    });
    lifecycle.current = controller;
    const hide = () => { if (!visible()) controller.stop(); };
    const observer = new MutationObserver(hide);
    for (let host = panel.current?.parentElement; host; host = host.parentElement) {
      observer.observe(host, { attributes: true, attributeFilter: ["hidden", "inert"] });
    }
    const leave = () => controller.stop();
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("pagehide", leave);
    return () => {
      mounted = false;
      lifecycle.current = null;
      controller.stop();
      observer.disconnect();
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("pagehide", leave);
    };
  }, [local]);

  function stopTracking() {
    const job = tracking.current;
    tracking.current = null;
    job?.abort();
    if (job) trackingStop.current?.();
  }

  async function startTracking() {
    const video = ref.current;
    const stream = video?.srcObject;
    const actionAvailable = () => gestureMode === "zoom" ? !!zoomCallback.current : !!callback.current;
    if (!video || !stream || !localOcr || state !== "live" || tracking.current || !actionAvailable()) return;
    const job = new AbortController();
    tracking.current = job;
    setGesture("starting");
    const allowed = () => tracking.current === job && !job.signal.aborted &&
      video.srcObject === stream && visible() && actionAvailable();
    const worker = await openLocalHandInference(job.signal);
    if (!allowed()) { worker?.close(); return; }
    if (!worker) { stopTracking(); setGesture("unavailable"); return; }

    const control = gestureMode === "zoom"
      ? createLiveSceneZoom(delta => {
        const bounded = safeSceneZoom(delta);
        if (allowed() && bounded !== null) zoomCallback.current?.(bounded);
      })
      : createLiveSceneGrab(change => {
        if (!allowed()) return;
        const bounded = safeSceneGesture(change);
        if (bounded) callback.current?.(bounded);
        else stopTracking();
      }, reportPointer);
    const detector = createOfflineSceneHandSession<LocalRgbFrame>({
      allowed, detect: frame => worker.detect(frame), publish: control.consume,
    });
    let timer: ReturnType<typeof setTimeout>;
    job.signal.addEventListener("abort", () => { detector.stop(); clearTimeout(timer); control.reset(); }, { once: true });
    if (!detector.start()) { stopTracking(); setGesture("unavailable"); return; }
    setGesture("live");

    async function tick() {
      if (!allowed() || !video || !worker) return;
      try {
        const frame = sampleGestureFrame(video);
        if (frame) await detector.submit(frame, Math.round(performance.now()));
        else control.reset();
      } catch {
        if (allowed()) { stopTracking(); setGesture("unavailable"); }
        return;
      }
      if (!allowed()) return;
      if (!worker.active()) { stopTracking(); setGesture("unavailable"); return; }
      timer = setTimeout(() => { void tick(); }, 90);
    }
    timer = setTimeout(() => { void tick(); }, 90);
  }

  async function readFrame() {
    const video = ref.current;
    if (!video || !localOcr || !ready || state !== "live" || !visible()
        || !video.srcObject || pendingOcr.current) return;
    const job = new AbortController();
    pendingOcr.current = job;
    setReading(true);
    setOcrText("");
    setOcrMessage("");
    try {
      const result = await readSelectedLocalPng({
        image_base64: readSceneCameraFrame(video), language, confirmed: true,
      }, job.signal);
      if (pendingOcr.current !== job || job.signal.aborted) return;
      setOcrText(result.text);
      setOcrMessage(result.text ? "Yerel OCR sonucu. Metin komut olarak çalıştırılmaz." : "Metin bulunamadı.");
    } catch (error) {
      if (pendingOcr.current !== job || job.signal.aborted) return;
      setOcrMessage(error instanceof Error ? error.message : "Yerel OCR kullanılamıyor.");
    } finally {
      if (pendingOcr.current === job) {
        pendingOcr.current = null;
        setReading(false);
      }
    }
  }

  if (!local) return <p className="p-2 text-xs">Kamera önizlemesi yalnızca güvenli yerel AURA oturumunda kullanılabilir.</p>;
  const busy = state === "live" || state === "requesting";
  return <section ref={panel} aria-label="Yerel kamera önizlemesi" className="space-y-2 p-2 text-xs">
    <p>Kayıt kapalı. Mikrofon kullanılmaz. Analiz için ayrı bir düğmeye basman gerekir.
      {onGesture ? " El kontrolü yalnız bu sahneyi etkiler." : ""}</p>
    <p role="status" aria-live="polite">{state === "live" ? (ready ? "Kamera açık · Canlı görüntü" : "Kamera açık · Görüntü bekleniyor") : state === "requesting" ? "Kamera izni bekleniyor"
      : state === "unavailable" ? "Kamera açılamadı. İzni, cihazı ve başka bir açık kamera önizlemesi olup olmadığını kontrol et." : "Kamera kapalı"}</p>
    <button className="astral-pill" type="button" onClick={() => {
      if (busy) lifecycle.current?.stop();
      else void lifecycle.current?.start();
    }}>{busy ? "Kamerayı durdur" : "Yerel kamerayı aç"}</button>
    <video ref={ref} onLoadedData={() => {
      if (ref.current?.srcObject && visible()) setReady(true);
    }} onEmptied={() => setReady(false)} onError={() => lifecycle.current?.stop("unavailable")} muted autoPlay playsInline disablePictureInPicture aria-label="Yerel kamera görüntüsü"
      className="max-h-40 max-w-full" hidden={state !== "live"} />
    {localOcr && state === "live" && onGesture && <>
      {onZoom && <label className="block">El kontrolü modu
        <select className="ml-2" value={gestureMode} disabled={gesture === "starting" || gesture === "live"}
          onChange={event => {
            const value = event.currentTarget.value;
            if (value === "grab" || value === "zoom") setGestureMode(value);
          }}>
          <option value="grab">Tek elle seç ve döndür</option>
          <option value="zoom">İki elle yakınlaştır</option>
        </select>
      </label>}
      <button className="astral-pill" type="button" onClick={() => {
        if (tracking.current) { stopTracking(); setGesture("off"); }
        else void startTracking();
      }}>{gesture === "starting" || gesture === "live" ? "El kontrolünü durdur" : "El kontrolünü başlat"}</button>
      {gesture !== "off" && <p role="status">{gesture === "starting" ? "Yerel el modeli başlatılıyor."
        : gesture === "live" ? (gestureMode === "zoom"
          ? "El kontrolü açık. İki elini sabit tut, sonra açıp kapatarak yakınlaştır veya uzaklaştır."
          : "El kontrolü açık. Başparmak ve işaret parmağını birleştirip modeli seç ve döndür.")
        : "Yerel el modeli kullanılamıyor. Kamera önizlemesi etkilenmedi."}</p>}
    </>}
    {localOcr && state === "live" && ready && <>
      <SelectedFrameObjects readFrame={() => {
        if (!ref.current?.srcObject || !visible()) throw new Error("Kamera kapalı.");
        return readSceneCameraFrame(ref.current);
      }} />
      <label className="block">Metin okuma dili <select disabled={reading} value={language}
        onChange={event => {
          const value = event.currentTarget.value;
          if (value === "eng" || value === "tur" || value === "eng+tur") setLanguage(value);
        }}>
        <option value="tur">Türkçe</option><option value="eng">İngilizce</option>
        <option value="eng+tur">Türkçe ve İngilizce</option>
      </select></label>
      <button className="astral-pill" type="button" disabled={reading} onClick={() => void readFrame()}>
        {reading ? "Yerelde okunuyor…" : "Bu karedeki metni yerelde oku"}
      </button>
      {ocrMessage && <p role="status">{ocrMessage}</p>}
      {ocrText && <p className="whitespace-pre-wrap break-words">{ocrText}</p>}
    </>}
  </section>;
}
