import { useEffect, useRef, useState } from "react";
import { canDescribeLocalProductFrame, describeLocalProductFrame } from "../api/client";
import type { ProductFrameObservation } from "../spatial/productFrame";
import { readSceneCameraFrame } from "../spatial/sceneCameraOcr";
import {
  cameraIssueMessage, createSceneCameraSession, type CameraFacingPreference, type CameraIssue, type CameraPreviewState,
} from "../spatial/sceneCameraSession";

const PNG_PREFIX = "data:image/png;base64,";

type Result = ProductFrameObservation | { kind: "request_error"; text: string };

function observationLabel(kind: "observed" | "uncertain" | "legacy"): string {
  if (kind === "uncertain") return "Nesne belirsiz";
  if (kind === "legacy") return "Model tahmini (belirsizlik bildirilmedi)";
  return "Modelin görsel gözlemi";
}

export default function LocalProductCamera() {
  const [camera, setCamera] = useState<CameraPreviewState>("off");
  const [issue, setIssue] = useState<CameraIssue>();
  const [facing, setFacing] = useState<CameraFacingPreference>("auto");
  const [ready, setReady] = useState(false);
  const [frame, setFrame] = useState<string | null>(null);
  const [result, setResult] = useState<Result | null>(null);
  const [waiting, setWaiting] = useState(false);
  const videoRef = useRef<HTMLVideoElement>(null);
  const session = useRef<ReturnType<typeof createSceneCameraSession> | null>(null);
  const pending = useRef<AbortController | null>(null);
  const frozen = useRef<string | null>(null);
  const available = canDescribeLocalProductFrame() && typeof navigator.mediaDevices?.getUserMedia === "function";

  function discardFrame() {
    pending.current?.abort();
    pending.current = null;
    frozen.current = null;
    setFrame(null);
    setResult(null);
    setWaiting(false);
  }

  useEffect(() => {
    const video = videoRef.current;
    if (!available || !video) return;
    let mounted = true;
    const nextSession = createSceneCameraSession({
      allowed: () => mounted && document.visibilityState === "visible",
      request: constraints => navigator.mediaDevices.getUserMedia(constraints),
      publish: (state, stream, nextIssue) => {
        video.srcObject = stream;
        if (mounted) {
          setReady(false);
          setCamera(state);
          setIssue(nextIssue);
        }
      },
    });
    session.current = nextSession;
    const clear = () => { discardFrame(); nextSession.stop(); };
    const visibilityChanged = () => { if (document.visibilityState !== "visible") clear(); };
    document.addEventListener("visibilitychange", visibilityChanged);
    window.addEventListener("pagehide", clear);
    return () => {
      mounted = false;
      session.current = null;
      pending.current?.abort();
      pending.current = null;
      frozen.current = null;
      nextSession.stop();
      document.removeEventListener("visibilitychange", visibilityChanged);
      window.removeEventListener("pagehide", clear);
    };
  }, [available]);

  function openCamera() {
    if (!session.current || document.visibilityState !== "visible") return;
    discardFrame();
    void session.current.start(facing);
  }

  function freezeFrame() {
    const video = videoRef.current;
    if (camera !== "live" || !video?.srcObject || !ready || document.visibilityState !== "visible") return;
    try {
      const image = readSceneCameraFrame(video);
      session.current?.stop();
      frozen.current = image;
      setFrame(image);
      setResult(null);
    } catch (error) {
      setResult({ text: error instanceof Error ? error.message : "Kamera karesi alınamadı.", kind: "request_error" });
    }
  }

  async function sendFrame() {
    if (!frame || frozen.current !== frame || pending.current || camera !== "off"
        || document.visibilityState !== "visible") return;
    const job = new AbortController();
    pending.current = job;
    setWaiting(true);
    setResult(null);
    try {
      const observation = await describeLocalProductFrame(frame, job.signal);
      if (pending.current !== job || job.signal.aborted) return;
      setResult(observation);
    } catch {
      if (pending.current !== job || job.signal.aborted) return;
      setResult({ text: "Yerel model nesneyi açıklayamadı. Görüntü modelinin Core üzerinde çalıştığını kontrol et.", kind: "request_error" });
    } finally {
      if (pending.current === job) {
        pending.current = null;
        setWaiting(false);
      }
    }
  }

  const completed = !!result && result.kind !== "request_error";
  const retryWithNewFrame = camera === "off" && !!frame
    && (result?.kind === "no_product" || result?.kind === "uncertain");

  return <section className="astral-card space-y-3" aria-label="Kameradan nesne tanıma">
    <h3>Kameradan nesne tanıma</h3>
    {!available ? <p>Bu özellik yalnızca aynı cihazdaki güvenli AURA oturumunda kullanılabilir.</p> : <>
      <p>Kamera yalnız sen açınca çalışır. Ses kaydedilmez. Model, yalnızca seçip onayladığın tek kareyi alır.
        Kişileri ve özel belgeleri kadraj dışında tut.</p>
      <p role="status">{camera === "live" ? "Kamera açık" : camera === "requesting" ? "Kamera izni bekleniyor"
        : issue ? cameraIssueMessage(issue)
        : camera === "unavailable" ? cameraIssueMessage("unknown") : "Kamera kapalı"}</p>
      <label className="block">Kamera tercihi
        <select className="ml-2" value={facing} disabled={camera === "requesting" || camera === "live"}
          onChange={event => {
            const value = event.currentTarget.value;
            if (value === "auto" || value === "environment" || value === "user") setFacing(value);
          }}>
          <option value="auto">Otomatik</option>
          <option value="environment">Arka kamera öncelikli</option>
          <option value="user">Ön kamera öncelikli</option>
        </select>
      </label>
      <p className="text-sm">Tercih, kamerayı bir sonraki açışında ve cihaz destekliyorsa uygulanır.</p>
      {camera === "off" || camera === "unavailable" ? !retryWithNewFrame &&
        <button className="astral-pill" type="button" onClick={openCamera}>Kamerayı aç</button>
        : <button className="astral-pill" type="button" onClick={() => session.current?.stop()}>
        Kamerayı durdur
      </button>}
      <video ref={videoRef} autoPlay muted playsInline disablePictureInPicture
        aria-label="Nesne için canlı kamera önizlemesi" className="max-h-60 max-w-full" hidden={camera !== "live"}
        onLoadedData={() => setReady(true)} onError={() => session.current?.stop("unavailable", "buffer")} />
      {camera === "live" && <button className="astral-pill" type="button" disabled={!ready} onClick={freezeFrame}>
        Tek kare al
      </button>}
      {frame && <>
        <p>{waiting ? "Onayladığın tek kare yerel modele gönderildi." : completed ? "Yerel modelin incelediği kare."
          : result ? "İstek tamamlanamadı. Bu kareyi silebilir veya yeniden deneyebilirsin."
          : "Bu kare henüz gönderilmedi. Yalnızca yerel AURA görüntü modeline göndermek için onayla."}</p>
        <img src={PNG_PREFIX + frame} alt="Gönderilmek üzere seçilen kamera karesi" className="max-h-60 max-w-full" />
        <button className="astral-pill" type="button" disabled={waiting || completed} onClick={() => void sendFrame()}>
          {waiting ? "Yerel model inceliyor…" : completed ? "Kare incelendi" : "Bu kareyi yerel modele gönder"}
        </button>
        <button className="astral-pill" type="button" onClick={discardFrame}>
          {waiting ? "İsteği iptal et ve kareyi sil" : "Kareyi sil"}
        </button>
      </>}
      {result && <div role="status" aria-atomic="true" className="break-words">
        {result.kind === "request_error" ? <p>{result.text}</p>
          : result.kind === "no_product" ? <p>Model bu karede tanımlanabilir bir ürün belirleyemedi.</p>
          : <p>{observationLabel(result.kind)}: {result.description}</p>}
        {(result.kind === "no_product" || result.kind === "uncertain")
          && <p>Yeniden denemek için nesneyi tek başına, iyi ışıkta ve kadrajın ortasında tut.</p>}
        {completed && <p>Sonuç katalog doğrulaması değildir; marka ve modeli ayrıca kontrol et.</p>}
      </div>}
      {retryWithNewFrame && <button className="astral-pill" type="button" onClick={openCamera}>
        Yeni kareyle dene
      </button>}
    </>}
  </section>;
}
