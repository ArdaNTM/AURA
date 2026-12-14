import { createSpectrumPublisher } from "./audioSpectrum";
import { useCallback, useEffect, useRef, useState } from "react";
import { transcribeLocalAudio } from "../api/client";

type VoiceState = "unavailable" | "idle" | "requesting" | "recording" | "transcribing" | "error";
type Capture = {
  stream?: MediaStream;
  recorder?: MediaRecorder;
  request: AbortController;
  explicitlyStopped?: boolean;
};

function supportsLocalCapture(): boolean {
  return typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia
    && typeof MediaRecorder !== "undefined";
}

function dispose(capture: Capture) {
  capture.request.abort();
  const recorder = capture.recorder;
  if (recorder) {
    recorder.onstart = recorder.onstop = recorder.onerror = recorder.ondataavailable = null;
    if (recorder.state !== "inactive") {
      try { recorder.stop(); } catch { /* The local stream is released below. */ }
    }
  }
  capture.stream?.getTracks().forEach(track => track.stop());
}

function normalizeDirective(transcript: string): string {
  const trimmed = transcript.trim();
  // Preserve wake-word compatibility, while ENTER remains explicit execution confirmation.
  return trimmed.replace(/^aura\b[\s,.:;!-]*/i, "").trim() || trimmed;
}

export function useAuraVoice(onDirective: (value: string) => void) {
  const captureRef = useRef<Capture | null>(null);
  const [state, setState] = useState<VoiceState>(() => supportsLocalCapture() ? "idle" : "unavailable");
  const [message, setMessage] = useState("Yerel ses tanıma hazır.");
  const [amplitude, setAmplitude] = useState(0);

  const stop = useCallback(() => {
    const capture = captureRef.current;
    if (!capture) return;
    if (capture.recorder?.state === "recording") {
      // Only this explicit stop asks to transcribe. Pending permission,
      // subsequent stop and unmount instead cancel the whole turn.
      capture.explicitlyStopped = true;
      capture.recorder.stop();
      return;
    }
    captureRef.current = null;
    dispose(capture);
    setState("idle");
    setMessage("Ses işlemi iptal edildi.");
  }, []);

  const start = useCallback(() => {
    if (captureRef.current || !supportsLocalCapture()) return;
    const capture: Capture = { request: new AbortController() };
    captureRef.current = capture;
    setState("requesting");
    setMessage("Mikrofon izni bekleniyor.");
    const current = () => captureRef.current === capture;
    const fail = (message: string) => {
      if (!current()) return;
      captureRef.current = null;
      dispose(capture);
      setState("error");
      setMessage(message);
    };
    void navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
      if (!current()) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      capture.stream = stream;
      const chunks: BlobPart[] = [];
      const preferredType = ["audio/webm;codecs=opus", "audio/webm", "audio/ogg", "audio/mp4"]
        .find(type => MediaRecorder.isTypeSupported(type));
      const recorder = preferredType ? new MediaRecorder(stream, { mimeType: preferredType }) : new MediaRecorder(stream);
      capture.recorder = recorder;
      recorder.ondataavailable = event => {
        if (current() && event.data.size > 0) chunks.push(event.data);
      };
      recorder.onstart = () => {
        if (!current()) return;
        setState("recording");
        setMessage("Yerel kayıt sürüyor. Bitince dinlemeyi durdur.");
      };
      recorder.onerror = () => fail("Mikrofon kaydı başarısız oldu.");
      recorder.onstop = () => {
        stream.getTracks().forEach(track => track.stop());
        if (!current()) return;
        if (!capture.explicitlyStopped) return fail("Mikrofon kaydı beklenmedik biçimde durdu.");
        const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        if (!blob.size) return fail("Ses kaydedilemedi.");
        setState("transcribing");
        setMessage("Ses yerelde metne dönüştürülüyor.");
        void transcribeLocalAudio(blob, capture.request.signal).then(result => {
          if (!current()) return;
          captureRef.current = null;
          setState("idle");
          if (result.text.trim()) onDirective(normalizeDirective(result.text));
          setMessage(result.text.trim() ? "Konuşma metni incelemeye hazır." : "Konuşma algılanmadı.");
        }).catch(() => fail("Yerel ses tanıma başarısız oldu. Tekrar deneyebilir veya yazabilirsin."));
      };
      recorder.start();
    }).catch(() => fail("Mikrofona erişilemedi. İzni kontrol et veya yazarak devam et."));
  }, [onDirective]);

  useEffect(() => {
    if (state !== "recording" || !captureRef.current?.stream) {
      setAmplitude(0);
      return;
    }
    let context: AudioContext;
    try { context = new AudioContext(); } catch { setAmplitude(0); return; }
    const source = context.createMediaStreamSource(captureRef.current.stream);
    const analyser = context.createAnalyser();
    analyser.fftSize = 1024;
    source.connect(analyser);
    const samples = new Float32Array(analyser.fftSize);
    const publishSpectrum = createSpectrumPublisher(analyser, "microphone");
    let frame = 0;
    let last = 0;
    const animate = (now: number) => {
      if (now - last >= 50) {
        last = now;
        analyser.getFloatTimeDomainData(samples);
        const rms = Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
        setAmplitude(Math.min(1, rms * 5));
        publishSpectrum(now);
      }
      frame = requestAnimationFrame(animate);
    };
    void context.resume().catch(() => undefined);
    frame = requestAnimationFrame(animate);
    return () => {
      cancelAnimationFrame(frame);
      source.disconnect(); analyser.disconnect();
      void context.close().catch(() => undefined);
    };
  }, [state]);

  useEffect(() => () => {
    const capture = captureRef.current;
    captureRef.current = null;
    if (capture) dispose(capture);
  }, []);

  return { available: supportsLocalCapture(), amplitude, message, start, state, stop };
}
