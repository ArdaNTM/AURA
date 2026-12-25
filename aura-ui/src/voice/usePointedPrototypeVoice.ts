import { useEffect, useRef, useState } from "react";
import { allowChatManagedApps, transcribeLocalAudio } from "../api/client";
import { createPointedVoiceBinding, normalizePointedVoiceText, type PointedVoiceTicket } from "../spatial/pointedVoiceBinding";
import { isSceneDimensionDraft } from "../spatial/sceneGestureBoundary";
import { recordPointedVoice } from "./recordPointedVoice";

export function usePointedPrototypeVoice(current: object | null) {
  const identity = useRef(current);
  identity.current = current;
  const binding = useRef(createPointedVoiceBinding()).current;
  const recording = useRef<{ job: AbortController; ticket: PointedVoiceTicket } | null>(null);
  const review = useRef<{ ticket: PointedVoiceTicket; text: string } | null>(null);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [ready, setReady] = useState(false);
  const [status, setStatus] = useState("");

  function clear(reason = "") {
    const interrupted = recording.current !== null || review.current !== null;
    binding.clear();
    recording.current?.job.abort();
    recording.current = null;
    review.current = null;
    setDraft("");
    setReady(false);
    setBusy(false);
    if (interrupted && reason) setStatus(reason);
  }

  function observe(hit: boolean) {
    const target = identity.current;
    if (!target || !hit || document.visibilityState !== "visible") {
      clear("İşaret edilen model artık geçerli değil; ses taslağı iptal edildi.");
      return;
    }
    binding.observe(target, true);
    setReady(true);
  }

  useEffect(() => {
    clear();
  }, [current]);

  useEffect(() => {
    const statusCheck = () => {
      const target = identity.current;
      if (document.visibilityState !== "visible" || !target ||
          (recording.current && !binding.canUse(recording.current.ticket, target)) ||
          (review.current && !binding.canUse(review.current.ticket, target))) {
        clear("Güncel hedef kaybolduğu için ses taslağı iptal edildi.");
      } else if (!binding.ticket(target)) setReady(false);
    };
    document.addEventListener("visibilitychange", statusCheck);
    const interval = window.setInterval(statusCheck, 125);
    return () => {
      window.clearInterval(interval);
      document.removeEventListener("visibilitychange", statusCheck);
      binding.clear();
      recording.current?.job.abort();
      recording.current = null;
      review.current = null;
    };
  }, [binding]);

  async function start() {
    const target = identity.current;
    const ticket = target ? binding.ticket(target) : null;
    if (!ticket || !target || recording.current || document.visibilityState !== "visible" || !allowChatManagedApps()
        || typeof navigator.mediaDevices?.getUserMedia !== "function" || typeof MediaRecorder === "undefined") return;
    review.current = null;
    setDraft("");
    const job = new AbortController();
    recording.current = { job, ticket };
    setBusy(true);
    setStatus("İşaret ettiğin model için en fazla dört saniye dinleniyor.");
    const matching = () => recording.current?.job === job && !job.signal.aborted
      && identity.current === target && document.visibilityState === "visible" && binding.canUse(ticket, target);
    try {
      const audio = await recordPointedVoice(job.signal);
      if (!matching()) return;
      setStatus("Ses yalnız yerel Core’da metne çevriliyor.");
      const result = await transcribeLocalAudio(audio, AbortSignal.any([job.signal, AbortSignal.timeout(10_000)]));
      if (!matching()) return;
      const text = typeof result.text === "string" && result.text.length <= 160 ? normalizePointedVoiceText(result.text) : "";
      if (!text || text.length > 160) throw new Error("Geçerli kısa ses komutu alınamadı.");
      review.current = { ticket, text };
      setDraft(text);
      setStatus("Taslak hazır. Henüz model değiştirilmedi.");
    } catch {
      if (matching()) setStatus("Yerel ses komutu alınamadı.");
    } finally {
      if (recording.current?.job === job) { recording.current = null; setBusy(false); }
    }
  }

  function editDraft(value: string) {
    if (!review.current || value.length > 160) return;
    review.current.text = value;
    setDraft(value);
  }

  function takeReviewedDraft(): string | null {
    const target = identity.current;
    const pending = review.current;
    if (!target || !pending || document.visibilityState !== "visible" || !binding.canUse(pending.ticket, target)) {
      clear("Ses taslağının işaret edilen hedefi değişti.");
      return null;
    }
    if (!isSceneDimensionDraft(pending.text)) {
      setStatus("İşaret ve ses yalnız bu modelin boyut düzenlemesini kabul eder. Taslağı kontrol et.");
      return null;
    }
    review.current = null;
    setDraft("");
    return pending.text.trim();
  }

  return { observe, clear, start, ready, busy, draft, status, editDraft, takeReviewedDraft };
}
