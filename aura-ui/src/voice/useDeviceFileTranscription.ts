import { useCallback, useEffect, useRef, useState } from "react";
import { deviceMicrophoneSupported, useDeviceMicrophone } from "./useDeviceMicrophone";

const DEVICE_KEY = /^aura-web-[A-Za-z0-9_-]{43}$/;
const WAV_HEADER = 44;
const MAX_WAV = WAV_HEADER + 16000 * 2 * 15;
const MAX_DRAFT = 4000;

function sameOriginHeaders(key: string, type: string) {
  return { Authorization: "Bearer " + key, "Content-Type": type, Accept: "application/json" };
}

async function validWav(file: File) {
  if (file.size <= WAV_HEADER || file.size > MAX_WAV || (file.size - WAV_HEADER) % 2 !== 0) return false;
  const header = new DataView(await file.slice(0, WAV_HEADER).arrayBuffer());
  return header.byteLength === WAV_HEADER &&
    header.getUint32(0) === 0x52494646 && header.getUint32(4, true) === file.size - 8 &&
    header.getUint32(8) === 0x57415645 && header.getUint32(12) === 0x666d7420 &&
    header.getUint32(16, true) === 16 && header.getUint16(20, true) === 1 &&
    header.getUint16(22, true) === 1 && header.getUint32(24, true) === 16000 &&
    header.getUint32(28, true) === 32000 && header.getUint16(32, true) === 2 &&
    header.getUint16(34, true) === 16 && header.getUint32(36) === 0x64617461 &&
    header.getUint32(40, true) === file.size - WAV_HEADER;
}

function record(result: unknown): result is Record<string, unknown> {
  return !!result && typeof result === "object" && !Array.isArray(result);
}

async function transcriptionStatus(key: string, signal: AbortSignal) {
  const response = await fetch("/chat/voice/transcribe-status", {
    method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal,
    headers: sameOriginHeaders(key, "application/json"), body: "{}",
  });
  if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/json") return null;
  const result: unknown = await response.json();
  if (!record(result) || Object.keys(result).length !== 1 || result.available !== true) return null;
  return { microphone: response.headers.get("X-AURA-Device-Microphone") === "1" };
}

export function useDeviceFileTranscription() {
  const [available, setAvailable] = useState(false);
  const [microphoneAllowed, setMicrophoneAllowed] = useState(false);
  const microphone = useDeviceMicrophone();
  const cancelMicrophone = microphone.cancel;
  const [file, setFile] = useState<File | null>(null);
  const [revision, setRevision] = useState(0);
  const [review, setReview] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [notice, setNotice] = useState("");
  const probe = useRef<AbortController | null>(null);
  const conversion = useRef<AbortController | null>(null);

  const release = useCallback(() => {
    const active = conversion.current;
    conversion.current = null;
    active?.abort();
  }, []);
  const releaseProbe = useCallback(() => {
    const active = probe.current;
    probe.current = null;
    active?.abort();
  }, []);
  const clearFile = useCallback(() => {
    setFile(null);
    setRevision(value => value + 1);
  }, []);
  const clearReview = useCallback(() => {
    setReview(null);
    setNotice("");
  }, []);
  const stop = useCallback(() => {
    cancelMicrophone();
    release();
    setWorking(false);
    clearFile();
    clearReview();
  }, [cancelMicrophone, clearFile, clearReview, release]);
  const reset = useCallback(() => {
    stop();
    releaseProbe();
    setAvailable(false);
    setMicrophoneAllowed(false);
  }, [releaseProbe, stop]);

  useEffect(() => {
    function visibility() {
      if (document.hidden && conversion.current) stop();
    }
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", reset);
    return () => {
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", reset);
      release();
      releaseProbe();
    };
  }, [release, releaseProbe, reset, stop]);

  async function check(key: string) {
    reset();
    if (!DEVICE_KEY.test(key)) return;
    const controller = new AbortController();
    probe.current = controller;
    const timer = setTimeout(() => controller.abort(), 5000);
    try {
      const ready = await transcriptionStatus(key, controller.signal);
      if (probe.current === controller && ready) {
        setAvailable(true);
        setMicrophoneAllowed(ready.microphone && deviceMicrophoneSupported());
      }
    } catch { /* Older or text-only servers leave the optional panel hidden. */ }
    finally {
      clearTimeout(timer);
      if (probe.current === controller) probe.current = null;
    }
  }

  function choose(candidate: File | null) {
    if (conversion.current || review !== null) return;
    if (candidate && (candidate.size <= WAV_HEADER || candidate.size > MAX_WAV)) {
      clearFile();
      setNotice("En fazla 15 saniyelik bir WAV dosyası seç.");
      return;
    }
    setFile(candidate);
    setNotice("");
  }

  function startMicrophone(key: string, pauseStop = false) {
    if (!available || !microphoneAllowed || file || review !== null || conversion.current || !DEVICE_KEY.test(key)) return;
    void microphone.start(async signal => {
      // The visible indicator is not an authorization cache for a new use.
      const current = await transcriptionStatus(key, signal);
      if (!current?.microphone && !signal.aborted) setMicrophoneAllowed(false);
      return current?.microphone === true;
    }, choose, pauseStop);
  }

  async function convert(key: string) {
    if (!available || !file || review !== null || conversion.current || microphone.phase !== "idle" ||
        document.hidden || !DEVICE_KEY.test(key)) return;
    return convertFile(key, file);
  }

  function stopAndConvert(key: string, handoff?: (text: string) => boolean, settled?: () => void) {
    if (!available || !microphoneAllowed || microphone.phase !== "recording" || file ||
        review !== null || conversion.current || document.hidden || !DEVICE_KEY.test(key)) return false;
    return microphone.stopAndConvert(recording => {
      // Preserve the local recording for an explicit retry if conversion fails.
      choose(recording);
      void convertFile(key, recording, handoff).finally(settled);
    });
  }

  async function convertFile(key: string, file: File, handoff?: (text: string) => boolean) {
    const controller = new AbortController();
    conversion.current = controller;
    setWorking(true);
    setNotice("Kayıt yazıya çevriliyor.");
    const timer = setTimeout(() => controller.abort(), 25000);
    try {
      const canonical = await validWav(file);
      if (conversion.current !== controller) return;
      if (!canonical) {
        clearFile();
        setNotice("Dosya mono, 16 kHz, 16 bit PCM WAV biçiminde olmalı.");
        return;
      }
      if (controller.signal.aborted || document.hidden) throw new Error("cancel");
      const response = await fetch("/chat/voice/transcribe", {
        method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: controller.signal,
        headers: sameOriginHeaders(key, "audio/wav"), body: file,
      });
      if (conversion.current !== controller) return;
      if (response.status === 401) {
        reset();
        return;
      }
      if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/json") {
        throw new Error("response");
      }
      const result: unknown = await response.json();
      if (conversion.current !== controller || controller.signal.aborted || document.hidden) return;
      if (!record(result) || Object.keys(result).length !== 1 || typeof result.text !== "string"
          || !result.text.trim() || result.text.length > MAX_DRAFT || result.text.includes(key)
          || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(result.text)) throw new Error("response");
      clearFile();
      if (handoff?.(result.text.trim())) {
        setNotice("Yazıya çevrilen kayıt sohbet isteği olarak gönderildi.");
      } else {
        setReview(result.text);
        setNotice("Yazıya çevrildi. İstersen düzenleyip mesaj taslağına ekle.");
      }
    } catch {
      if (conversion.current === controller) setNotice("Kayıt yazıya çevrilemedi. Henüz hiçbir mesaj gönderilmedi.");
    } finally {
      clearTimeout(timer);
      if (conversion.current === controller) {
        conversion.current = null;
        setWorking(false);
      }
    }
  }

  return { available, file, revision, review, working, notice, choose, convert, check, setReview, stop, reset,
    clearReview, microphoneAllowed, microphone, startMicrophone, stopAndConvert };
}
