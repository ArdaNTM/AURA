import { useCallback, useEffect, useRef, useState } from "react";
import { oneShotEndpoint } from "./oneShotEndpoint";

const RATE = 16000;
const PER_PACKET = 1600;
const PACKETS = 150;
const PREVIEW_PACKETS = 25;
const MAX_MS = 15000;
const WORKLET = "/aura-pcm-worklet.js";

type Session = {
  gate: AbortController;
  context: AudioContext;
  stream?: MediaStream;
  source?: MediaStreamAudioSourceNode;
  node?: AudioWorkletNode;
  silent?: GainNode;
  timer?: ReturnType<typeof setTimeout>;
  frames: Float32Array[];
  endpoint?: ReturnType<typeof oneShotEndpoint>;
  automaticReview: boolean;
  manualHold: boolean;
  complete: (file: File) => void;
  preview?: (file: File, signal: AbortSignal) => void;
};

function release(state: Session) {
  state.gate.abort();
  if (state.timer !== undefined) clearTimeout(state.timer);
  state.stream?.getTracks().forEach(track => track.stop());
  if (state.node) {
    state.node.port.onmessage = null;
    state.node.port.close();
  }
  state.source?.disconnect();
  state.node?.disconnect();
  state.silent?.disconnect();
  void state.context.close().catch(() => undefined);
}

function wav(packets: ReadonlyArray<Float32Array>) {
  const size = packets.length * PER_PACKET * 2;
  const bytes = new ArrayBuffer(44 + size);
  const view = new DataView(bytes);
  view.setUint32(0, 0x52494646); // RIFF
  view.setUint32(4, 36 + size, true);
  view.setUint32(8, 0x57415645); // WAVE
  view.setUint32(12, 0x666d7420); // fmt
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // linear PCM
  view.setUint16(22, 1, true);
  view.setUint32(24, RATE, true);
  view.setUint32(28, RATE * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  view.setUint32(36, 0x64617461); // data
  view.setUint32(40, size, true);
  let at = 44;
  for (const packet of packets) {
    for (const sample of packet) {
      const clipped = Number.isFinite(sample) ? Math.max(-1, Math.min(1, sample)) : 0;
      view.setInt16(at, Math.round(clipped * (clipped < 0 ? 32768 : 32767)), true);
      at += 2;
    }
  }
  return new File([bytes], "aura-mikrofon.wav", { type: "audio/wav" });
}

export function deviceMicrophoneSupported() {
  return typeof window !== "undefined" && window.isSecureContext &&
    window.top === window.self && window.location.pathname === "/cihaz" &&
    !!navigator.mediaDevices?.getUserMedia && typeof AudioContext === "function" &&
    typeof AudioWorkletNode === "function";
}

export function useDeviceMicrophone() {
  const current = useRef<Session | null>(null);
  const [phase, setPhase] = useState<"idle" | "starting" | "recording">("idle");
  const [notice, setNotice] = useState("");
  const [oneShot, setOneShot] = useState(false);
  const [automaticReview, setAutomaticReview] = useState(false);

  const detach = useCallback(() => {
    const state = current.current;
    current.current = null;
    if (state) release(state);
    return state;
  }, []);
  const cancel = useCallback(() => {
    const state = detach();
    if (state) state.frames.length = 0;
    setPhase("idle");
    setOneShot(false);
    setAutomaticReview(false);
    setNotice("");
  }, [detach]);
  const finish = useCallback((convert?: Session["complete"], paused = false) => {
    const state = detach();
    setPhase("idle");
    setOneShot(false);
    setAutomaticReview(false);
    if (state && state.frames.length >= (state.manualHold ? 3 : 1) && (!state.endpoint || state.endpoint.heard()) && !document.hidden) {
      const file = wav(state.frames);
      state.frames.length = 0;
      (convert ?? state.complete)(file);
      setNotice(state.automaticReview ? "Mikrofon kapalı. Bu kayıt için inceleme hazırlanıyor." : convert ? "Mikrofon kapatıldı." : paused
        ? "Duraklama algılandı. Mikrofon kapalı; kayıt yalnızca bu cihazda."
        : "Kayıt bu cihazda hazır. Yazıya çevir demeden yüklenmez.");
      return true;
    } else {
      if (state) state.frames.length = 0;
      setNotice("Kayıt çok kısa veya kullanılamıyor. Ses gönderilmedi.");
      return false;
    }
  }, [detach]);

  const stop = useCallback(() => finish(), [finish]);
  const stopAndConvert = useCallback((convert: Session["complete"]) =>
    current.current?.endpoint ? false : finish(convert), [finish]);

  useEffect(() => {
    const onVisibility = () => { if (document.hidden && current.current) cancel(); };
    document.addEventListener("visibilitychange", onVisibility);
    window.addEventListener("pagehide", cancel);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      window.removeEventListener("pagehide", cancel);
      const state = detach();
      if (state) state.frames.length = 0;
    };
  }, [cancel, detach]);

  async function start(ready: (signal: AbortSignal) => Promise<boolean>, complete: Session["complete"],
                       pauseStop = false, autoReview = false, manualHold = false,
                       preview?: Session["preview"], previewParts: 1 | 3 = 1) {
    if (current.current || !deviceMicrophoneSupported() || document.hidden || (autoReview && !pauseStop)) return;
    let context: AudioContext;
    try {
      // Resume within the explicit click so browsers with autoplay policy
      // don't suspend a recording while waiting for device authorization.
      context = new AudioContext();
    } catch {
      setNotice("Tarayıcı ses işlemcisini açamadı.");
      return;
    }
    const state: Session = { gate: new AbortController(), context, frames: [], complete, automaticReview: autoReview, manualHold, preview,
      ...(pauseStop ? { endpoint: oneShotEndpoint() } : {}) };
    const active = () => current.current === state && !state.gate.signal.aborted && !document.hidden;
    current.current = state;
    setPhase("starting");
    setOneShot(pauseStop);
    setAutomaticReview(autoReview);
    setNotice("");
    state.timer = setTimeout(() => {
      if (current.current !== state) return;
      cancel();
      setNotice("Mikrofon izni zamanında alınamadı. Ses gönderilmedi.");
    }, 12000);
    // An event-triggered resume rejection is safe even if a simultaneous
    // permission check fails first.
    const running = context.resume().then(() => true, () => false);
    const finishAtLimit = () => {
      if (!active()) return;
      if (!state.manualHold) { stop(); return; }
      cancel();
      setNotice("15 saniye doldu. Kayıt iptal edildi ve gönderilmedi.");
    };
    try {
      if (!Number.isInteger(context.sampleRate) || context.sampleRate < RATE ||
          context.sampleRate > 192000 || !context.audioWorklet) throw new Error("context");
      if (!await ready(state.gate.signal) || !active()) throw new Error("gate");
      const stream = await navigator.mediaDevices.getUserMedia({
        video: false, audio: { channelCount: { ideal: 1 }, echoCancellation: true },
      });
      if (!active()) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      state.stream = stream;
      for (const track of stream.getTracks()) {
        track.addEventListener("ended", () => { if (current.current === state) cancel(); }, { once: true });
      }
      state.source = context.createMediaStreamSource(stream);
      await context.audioWorklet.addModule(WORKLET);
      if (!await running || !active()) throw new Error("worklet");
      state.node = new AudioWorkletNode(context, "aura-pcm-processor");
      state.silent = context.createGain();
      state.silent.gain.value = 0;
      state.node.onprocessorerror = () => { if (current.current === state) cancel(); };
      state.node.port.onmessage = (event: MessageEvent<unknown>) => {
        if (!active() || !(event.data instanceof ArrayBuffer) ||
            event.data.byteLength !== PER_PACKET * 4 || state.frames.length >= PACKETS) return;
        const packet = new Float32Array(event.data);
        state.frames.push(packet);
        if (state.preview && state.frames.length % PREVIEW_PACKETS === 0 &&
            state.frames.length <= previewParts * PREVIEW_PACKETS) {
          state.preview(wav(state.frames.slice(-PREVIEW_PACKETS)), state.gate.signal);
        }
        const decision = state.endpoint?.observe(packet);
        if (decision === "silence") finish(undefined, true);
        else if (decision === "no-input") {
          cancel();
          setNotice("Belirgin ses algılanmadı. Mikrofon kapatıldı; kayıt saklanmadı.");
        } else if (state.frames.length === PACKETS) finishAtLimit();
      };
      state.source.connect(state.node);
      state.node.connect(state.silent);
      state.silent.connect(context.destination);
      clearTimeout(state.timer);
      state.timer = setTimeout(finishAtLimit, MAX_MS);
      setPhase("recording");
    } catch {
      if (current.current === state) {
        cancel();
        setNotice("Mikrofon açılamadı. İzni ve cihaz oturumunu kontrol et.");
      }
    }
  }
  return { phase, notice, oneShot, automaticReview, start, stop, stopAndConvert, cancel };
}
