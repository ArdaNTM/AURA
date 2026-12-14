import { useCallback, useEffect, useRef, useState } from "react";
import { speechChunks } from "../AuraJarvisBridge";
import { synthesizeLocalSpeech } from "../api/client";
import { OrderedAudioPlayback } from "./orderedAudioPlayback";
import { MAX_REHEARSAL_CHARS } from "./rehearsalSelection";

type ReplayState = "idle" | "preparing" | "playing" | "error";
type ReplayKind = "response" | "transcript";
type ReplaySession = { abort: AbortController; player: OrderedAudioPlayback; kind: ReplayKind };

/** Replay a deliberately selected response or reviewed transcript excerpt, without model inference or capture. */
export function useSpeechReplay(allowed: boolean) {
  const [state, setState] = useState<ReplayState>("idle");
  const [message, setMessage] = useState("");
  const [kind, setKind] = useState<ReplayKind>("response");
  const ref = useRef<ReplaySession | null>(null);

  const release = useCallback(() => {
    const session = ref.current;
    ref.current = null;
    if (!session) return;
    session.abort.abort();
    void session.player.close().catch(() => undefined);
  }, []);

  const stop = useCallback(() => {
    if (!ref.current) return;
    release();
    setState("idle");
    setMessage("Seslendirme durduruldu.");
  }, [release]);

  const stopTranscript = useCallback(() => {
    if (ref.current?.kind === "transcript") stop();
  }, [stop]);

  useEffect(() => { if (!allowed) stop(); }, [allowed, stop]);
  useEffect(() => {
    const hide = () => { if (document.hidden) stopTranscript(); };
    document.addEventListener("visibilitychange", hide);
    window.addEventListener("aura:voice-mute", stop);
    window.addEventListener("aura:voice-barge-in", stop);
    return () => {
      document.removeEventListener("visibilitychange", hide);
      window.removeEventListener("aura:voice-mute", stop);
      window.removeEventListener("aura:voice-barge-in", stop);
      release();
    };
  }, [stop, stopTranscript, release]);

  function play(raw: string, rate: number, playbackKind: ReplayKind = "response") {
    if (!allowed || ref.current || (playbackKind === "transcript" && document.hidden)) return;
    if (playbackKind === "transcript" && (!raw.trim() || raw.length > MAX_REHEARSAL_CHARS)) return;
    const chunks = playbackKind === "transcript" ? [raw] : speechChunks(raw.slice(0, 6000), 420);
    setKind(playbackKind);
    if (!chunks.length) {
      setState("error");
      setMessage("Bu yanıtta seslendirilecek metin bulunmuyor.");
      return;
    }
    const session: ReplaySession = { abort: new AbortController(), player: new OrderedAudioPlayback(), kind: playbackKind };
    ref.current = session;
    const current = () => ref.current === session && !session.abort.signal.aborted;
    setState("preparing");
    const bounded = raw.length > 6000;
    setMessage(bounded ? "Uzun yanıtın ilk 6000 karakteri hazırlanıyor." : "Ses hazırlanıyor.");
    // Do this synchronously in the button gesture, before network/decoding awaits.
    const ready = session.player.prepare();
    void (async () => {
      try {
        await ready;
        for (const chunk of chunks) {
          if (!current()) return;
          const audio = await synthesizeLocalSpeech(chunk, session.abort.signal);
          if (!current()) return;
          const bytes = Uint8Array.from(atob(audio.audio_base64), character => character.charCodeAt(0));
          await session.player.enqueue(new Blob([bytes], { type: audio.mime_type }), () => {
            if (!current()) return;
            setState("playing");
            setMessage(playbackKind === "transcript" ? "Seçili metin seslendiriliyor."
              : bounded ? "Yanıtın ilk 6000 karakteri seslendiriliyor." : "Yanıt seslendiriliyor.");
          }, rate);
        }
        if (current()) {
          setState("idle");
          setMessage("Seslendirme tamamlandı.");
        }
      } catch {
        if (current()) {
          setState("error");
          setMessage("Seslendirilemedi. Yerel ses sağlayıcısını kontrol edip yeniden dene.");
        }
      } finally {
        if (current()) ref.current = null;
        await session.player.close().catch(() => undefined);
      }
    })();
  }

  return { state, message, kind, play, stop, stopTranscript, active: state === "preparing" || state === "playing" };
}
