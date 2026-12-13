import { useEffect, useRef, useState } from "react";

type State = "idle" | "checking" | "no-core" | "not-ready" | "ready";

const messages: Record<State, string> = {
  idle: "",
  checking: "Yerel AURA bağlantısı kontrol ediliyor.",
  "no-core": "Bu adreste AURA Core yanıtı doğrulanamadı. Yerel AURA’yı başlatıp açılışta gösterilen arayüz adresini kullan.",
  "not-ready": "AURA Core yanıt veriyor ama hazır olduğu doğrulanamadı. Kurulumun tamamlanmasını bekleyip yeniden kontrol et.",
  ready: "AURA Core hazır. Bu kontrol sohbet, dil modeli veya mikrofonu sınamaz.",
};

async function coreResponds(path: "/live" | "/ready", signal: AbortSignal): Promise<boolean> {
  const response = await fetch(path, {
    method: "GET", credentials: "omit", redirect: "error", cache: "no-store",
    headers: { Accept: "application/json" }, signal,
  });
  if (response.status !== 200 || response.headers.get("content-type")?.split(";", 1)[0].trim() !== "application/json") {
    return false;
  }
  const body: unknown = await response.json();
  return typeof body === "object" && body !== null && !Array.isArray(body)
    && Object.keys(body).length === 1 && "status" in body && body.status === "ok";
}

export default function LocalCoreConnectionCheck() {
  const [state, setState] = useState<State>("idle");
  const pending = useRef<AbortController | null>(null);
  const localAddress = typeof window !== "undefined" && window.location.hostname === "127.0.0.1"
    && (window.location.protocol === "http:" || window.location.protocol === "https:");
  useEffect(() => () => {
    pending.current?.abort();
    pending.current = null;
  }, []);

  async function check() {
    if (!localAddress || pending.current) return;
    const controller = new AbortController();
    let live = false;
    pending.current = controller;
    setState("checking");
    const timer = window.setTimeout(() => controller.abort(), 4000);
    try {
      live = await coreResponds("/live", controller.signal);
      const ready = live && await coreResponds("/ready", controller.signal);
      if (pending.current === controller) setState(ready ? "ready" : live ? "not-ready" : "no-core");
    } catch {
      if (pending.current === controller) setState(live ? "not-ready" : "no-core");
    } finally {
      clearTimeout(timer);
      if (pending.current === controller) pending.current = null;
    }
  }

  return <details className="aura-home-replay">
    <summary>Bağlantıyı kontrol et</summary>
    {localAddress ? <>
      <p>Bu sayfanın adresindeki yerel AURA Core’u kontrol eder. Mesaj, mikrofon veya kamera verisi göndermez.</p>
      <button type="button" className="astral-pill" disabled={state === "checking"}
        onClick={() => void check()}>Yerel Core’u kontrol et</button>
      <p role="status" aria-live="polite" aria-atomic="true">{messages[state]}</p>
    </> : <p>Bu sayfadan yerel Core’a bağlantı sınanmaz. Yerel AURA’yı başlatıp açılışta gösterilen adresi kullan.</p>}
  </details>;
}
