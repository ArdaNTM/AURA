import { useCallback, useEffect, useRef, useState } from "react";
import { deviceMicrophoneSupported, useDeviceMicrophone } from "./useDeviceMicrophone";
import { WHISPER_TERMS_HEADER, whisperTermsWire } from "./whisperTerms";
import { MAX_WAV, trimWav, validSelection, validWav, WAV_HEADER } from "./deviceWavSelection";

const DEVICE_KEY = /^aura-web-[A-Za-z0-9_-]{43}$/;
const MAX_DRAFT = 4000;

function sameOriginHeaders(key: string, type: string) {
  return { Authorization: "Bearer " + key, "Content-Type": type, Accept: "application/json" };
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
  return { microphone: response.headers.get("X-AURA-Device-Microphone") === "1",
    glossary: response.headers.get(WHISPER_TERMS_HEADER) === "1" };
}

export function useDeviceFileTranscription() {
  const [available, setAvailable] = useState(false);
  const [glossaryAllowed, setGlossaryAllowed] = useState(false);
  const [glossary, setGlossary] = useState("");
  const [microphoneAllowed, setMicrophoneAllowed] = useState(false);
  const [livePreview, setLivePreview] = useState<string | null>(null);
  const [previewMode, setPreviewMode] = useState<false | "single" | "segments">(false);
  const microphone = useDeviceMicrophone();
  const cancelMicrophone = microphone.cancel;
  const [file, setFile] = useState<File | null>(null);
  const [revision, setRevision] = useState(0);
  const [review, setReview] = useState<string | null>(null);
  const [working, setWorking] = useState(false);
  const [reviewAudio, setReviewAudio] = useState<File | null>(null);
  const [alternative, setAlternative] = useState<string | null>(null);
  const [retryCount, setRetryCount] = useState(0);
  const attempt = useRef(new Set<string>());
  const retrying = useRef(false);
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
    setGlossary("");
    setRevision(value => value + 1);
  }, []);
  const clearAudio = useCallback(() => {
    if (retrying.current) {
      release();
      retrying.current = false;
      setWorking(false);
    }
    attempt.current.clear();
    setRetryCount(0);
    setReviewAudio(null);
    setAlternative(null);
  }, [release]);
  const clearReview = useCallback(() => {
    clearAudio();
    setReview(null);
    setNotice("");
  }, [clearAudio]);
  const stop = useCallback(() => {
    cancelMicrophone();
    release();
    setWorking(false);
    clearFile();
    clearReview();
  }, [cancelMicrophone, clearFile, clearReview, release]);
  const closePanel = useCallback(() => {
    setGlossary("");
    if (conversion.current && !retrying.current) stop();
    else {
      cancelMicrophone();
      clearAudio();
    }
  }, [cancelMicrophone, clearAudio, stop]);
  const reset = useCallback(() => {
    stop();
    releaseProbe();
    setAvailable(false);
    setGlossaryAllowed(false);
    setGlossary("");
    setMicrophoneAllowed(false);
  }, [releaseProbe, stop]);

  useEffect(() => {
    function visibility() {
      if (!document.hidden) return;
      closePanel();
    }
    document.addEventListener("visibilitychange", visibility);
    window.addEventListener("pagehide", reset);
    return () => {
      document.removeEventListener("visibilitychange", visibility);
      window.removeEventListener("pagehide", reset);
      release();
      releaseProbe();
    };
  }, [closePanel, release, releaseProbe, reset]);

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
        setGlossaryAllowed(ready.glossary);
        setMicrophoneAllowed(ready.microphone && deviceMicrophoneSupported());
      }
    } catch { /* Older or text-only servers leave the optional panel hidden. */ }
    finally {
      clearTimeout(timer);
      if (probe.current === controller) probe.current = null;
    }
  }

  useEffect(() => {
    if (microphone.phase !== "idle") return;
    setPreviewMode(false);
    setLivePreview(null);
  }, [microphone.phase]);

  function choose(candidate: File | null) {
    if (conversion.current || review !== null) return;
    setGlossary("");
    if (candidate && (candidate.size <= WAV_HEADER || candidate.size > MAX_WAV)) {
      clearFile();
      setNotice("En fazla 15 saniyelik bir WAV dosyası seç.");
      return;
    }
    setFile(candidate);
    setNotice("");
  }

  function startMicrophone(key: string, pauseStop = false, manualHold = false) {
    if (!available || !microphoneAllowed || file || review !== null || conversion.current || !DEVICE_KEY.test(key)) return;
    void microphone.start(async signal => {
      // The visible indicator is not an authorization cache for a new use.
      const current = await transcriptionStatus(key, signal);
      if (!current?.microphone && !signal.aborted) setMicrophoneAllowed(false);
      return current?.microphone === true;
    }, choose, pauseStop, false, manualHold);
  }

  // Each trusted gesture selects an explicit, bounded disclosure budget.
  function startPreview(key: string, getCurrentKey: () => string, segmented = false) {
    if (!available || !microphoneAllowed || file || review !== null || conversion.current ||
        microphone.phase !== "idle" || document.hidden || !DEVICE_KEY.test(key) || getCurrentKey() !== key) return;
    setPreviewMode(segmented ? "segments" : "single");
    let pending = false;
    let exhausted = false;
    setLivePreview(null);
    void microphone.start(async signal => {
      const current = await transcriptionStatus(key, signal);
      return current?.microphone === true && !signal.aborted && getCurrentKey() === key;
    }, choose, false, false, false, (recording, signal) => {
      if (signal.aborted || document.hidden || getCurrentKey() !== key || pending || exhausted) return;
      pending = true;
      void (async () => {
        const bounded = new AbortController();
        const abort = () => { exhausted = true; bounded.abort(); };
        signal.addEventListener("abort", abort, { once: true });
        const timer = setTimeout(abort, 5000);
        const active = () => !bounded.signal.aborted && !document.hidden && getCurrentKey() === key;
        try {
          const response = await fetch("/chat/voice/transcribe", {
            method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: bounded.signal,
            headers: sameOriginHeaders(key, "audio/wav"), body: recording,
          });
          if (!active()) return;
          if (response.status === 401) { reset(); return; }
          if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/json")
            throw new Error("response");
          const result: unknown = await response.json();
          if (!active()) return;
          if (!record(result) || Object.keys(result).length !== 1 || typeof result.text !== "string"
              || !result.text.trim() || result.text.length > MAX_DRAFT || result.text.includes(key)
              || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(result.text)) throw new Error("response");
          setLivePreview(previous => [previous, result.text].filter(Boolean).join(" ").slice(0, MAX_DRAFT));
        } catch { if (active()) setLivePreview(previous => previous ?? ""); }
        finally {
          pending = false;
          clearTimeout(timer);
          signal.removeEventListener("abort", abort);
        }
      })();
    }, segmented ? 3 : 1);
  }

  function listenForReview(key: string, getCurrentKey: () => string) {
    if (!available || !microphoneAllowed || file || review !== null || conversion.current ||
        document.hidden || !DEVICE_KEY.test(key) || getCurrentKey() !== key) return;
    void microphone.start(async signal => {
      const current = await transcriptionStatus(key, signal);
      // The initial click authorizes exactly this one turn; a changed account
      // or microphone entitlement cannot inherit the authorization.
      if (!current?.microphone && !signal.aborted) setMicrophoneAllowed(false);
      return current?.microphone === true && !signal.aborted && getCurrentKey() === key;
    }, recording => {
      if (document.hidden || getCurrentKey() !== key || conversion.current) return;
      // No direct handoff, retry buffer, glossary or auto-chat for this turn.
      void convertFile(key, recording, undefined, undefined, undefined, true);
    }, true, true);
  }

  async function convert(key: string, useGlossary = false) {
    if (!available || !file || review !== null || conversion.current || microphone.phase !== "idle" ||
        document.hidden || !DEVICE_KEY.test(key)) return;
    const supplied = useGlossary && glossaryAllowed ? whisperTermsWire(glossary) : null;
    if (useGlossary && !supplied) return;
    setGlossary("");
    return convertFile(key, file, undefined, undefined, supplied ?? undefined);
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

  function retrySelection(key: string, start: number, end: number) {
    const range = start + ":" + end;
    if (!available || !reviewAudio || review === null || conversion.current || alternative !== null ||
        document.hidden || !DEVICE_KEY.test(key) || !validSelection(reviewAudio, start, end) ||
        attempt.current.size >= 3) return;
    if (attempt.current.has(range)) {
      setNotice("Bu aralık zaten denendi. Başka bir bölüm seç.");
      return;
    }
    attempt.current.add(range);
    setRetryCount(attempt.current.size);
    void convertFile(key, reviewAudio, undefined, { start, end });
  }

  function acceptAlternative() {
    if (alternative === null || conversion.current) return;
    setReview(alternative);
    setAlternative(null);
    setNotice("Yeni metin incelemeye alındı. Sohbete gönderilmedi.");
  }

  async function convertFile(key: string, file: File, handoff?: (text: string) => boolean,
                             range?: { start: number; end: number }, supplied?: string, releaseAudio = false) {
    const controller = new AbortController();
    conversion.current = controller;
    retrying.current = !!range;
    setWorking(true);
    setNotice(range ? "Seçili bölüm yeniden yazıya çevriliyor." : "Kayıt yazıya çevriliyor.");
    const timer = setTimeout(() => controller.abort(), 25000);
    try {
      const payload = range ? await trimWav(file, range.start, range.end) : file;
      const canonical = range || await validWav(payload);
      if (conversion.current !== controller) return;
      if (!canonical) {
        clearFile();
        setNotice("Dosya mono, 16 kHz, 16 bit PCM WAV biçiminde olmalı.");
        return;
      }
      if (controller.signal.aborted || document.hidden) throw new Error("cancel");
      const response = await fetch("/chat/voice/transcribe", {
        method: "POST", cache: "no-store", credentials: "omit", redirect: "error", signal: controller.signal,
        headers: { ...sameOriginHeaders(key, "audio/wav"),
          ...(supplied ? { [WHISPER_TERMS_HEADER]: supplied } : {}) }, body: payload,
      });
      if (conversion.current !== controller) return;
      if (response.status === 401) {
        reset();
        return;
      }
      if (!response.ok || response.headers.get("content-type")?.split(";", 1)[0] !== "application/json"
          || (supplied && response.headers.get(WHISPER_TERMS_HEADER) !== "1")) {
        throw new Error("response");
      }
      const result: unknown = await response.json();
      if (conversion.current !== controller || controller.signal.aborted || document.hidden) return;
      if (!record(result) || Object.keys(result).length !== 1 || typeof result.text !== "string"
          || !result.text.trim() || result.text.length > MAX_DRAFT || result.text.includes(key)
          || /[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/.test(result.text)) throw new Error("response");
      if (range) {
        setAlternative(result.text);
        setNotice("Yeni metni incele. Mevcut metin değiştirilmedi.");
        return;
      }
      clearFile();
      if (handoff?.(result.text.trim())) {
        setNotice("Yazıya çevrilen kayıt sohbet isteği olarak gönderildi.");
      } else {
        if (!handoff && !releaseAudio) setReviewAudio(file);
        setReview(result.text);
        setNotice("Yazıya çevrildi. İstersen düzenleyip mesaj taslağına ekle.");
      }
    } catch {
      if (conversion.current === controller) setNotice(range
        ? "Seçili bölüm çevrilemedi. Düzenlediğin metin korundu."
        : "Kayıt yazıya çevrilemedi. Henüz hiçbir mesaj gönderilmedi.");
    } finally {
      clearTimeout(timer);
      if (conversion.current === controller) {
        conversion.current = null;
        retrying.current = false;
        setWorking(false);
      }
    }
  }

  return { available, file, revision, review, working, notice, choose, convert, check, setReview, stop, reset,
    clearReview, microphoneAllowed, microphone, startMicrophone, stopAndConvert, listenForReview,
    startPreview, previewMode, livePreview, glossaryAllowed, glossary, setGlossary, glossaryUsable: whisperTermsWire(glossary) !== null,
    reviewAudio, closePanel, retryCount, retrySelection, alternative, acceptAlternative,
    clearAudio: () => { clearAudio(); setNotice("Yerel ses kaldırıldı. İnceleme metni korundu."); },
    dismissAlternative: () => { setAlternative(null); setNotice("Mevcut metin korundu."); } };
}
