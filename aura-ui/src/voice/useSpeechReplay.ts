import { useCallback, useEffect, useRef, useState } from "react";
import { playChunksInOrder, speechChunks } from "./replySpeech";
import { synthesizeLocalSpeech } from "../api/client";
import { OrderedAudioPlayback } from "./orderedAudioPlayback";

type ReplayState = "idle" | "preparing" | "playing" | "error";
type ReplaySession = { abort: AbortController; player: OrderedAudioPlayback };

/** Replay only a deliberately selected response, without model inference or microphone capture. */
export function useSpeechReplay(allowed: boolean) {
  const [state, setState] = useState<ReplayState>("idle");
  const [message, setMessage] = useState("");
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

  useEffect(() => { if (!allowed) stop(); }, [allowed, stop]);
  useEffect(() => {
    window.addEventListener("aura:voice-mute", stop);
    window.addEventListener("aura:voice-barge-in", stop);
    return () => {
      window.removeEventListener("aura:voice-mute", stop);
      window.removeEventListener("aura:voice-barge-in", stop);
      release();
    };
  }, [stop, release]);

  function play(raw: string, rate: number) {
    if (!allowed || ref.current) return;
    const chunks = speechChunks(raw, 420);
    if (!chunks.length) {
      setState("error");
      setMessage("Bu yanıtta seslendirilecek metin bulunmuyor.");
      return;
    }
    const session: ReplaySession = { abort: new AbortController(), player: new OrderedAudioPlayback() };
    ref.current = session;
    const current = () => ref.current === session && !session.abort.signal.aborted;
    setState("preparing");
    setMessage("Ses hazırlanıyor.");
    // Do this synchronously in the button gesture, before network/decoding awaits.
    const ready = session.player.prepare();
    void (async () => {
      try {
        await ready;
        await playChunksInOrder(chunks, current, async chunk => {
          const audio = await synthesizeLocalSpeech(chunk, session.abort.signal);
          if (!current()) return;
          const bytes = Uint8Array.from(atob(audio.audio_base64), character => character.charCodeAt(0));
          await session.player.enqueue(new Blob([bytes], { type: audio.mime_type }), () => {
            if (!current()) return;
            setState("playing");
            setMessage("Yanıt seslendiriliyor.");
          }, rate);
        });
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

  return { state, message, play, stop, active: state === "preparing" || state === "playing" };
}
