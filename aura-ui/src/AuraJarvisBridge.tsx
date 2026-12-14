import { useEffect, useRef } from "react";

import { AuraApiError, respondAsAssistant, streamAssistantResponse, synthesizeLocalSpeech } from "./api/client";
import { OrderedAudioPlayback } from "./voice/orderedAudioPlayback";
import { playIncrementalSpeech } from "./voice/prefetchSpeech";
import { IncrementalSpeechQueue } from "./voice/incrementalSpeech";
import type { ModelTurnOutcome } from "./voice/modelTextTiming";

/** Speech text is presentation-only; untrusted research/tool evidence is untouched. */
export function normalizeSpeechText(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/!?\[([^\]]+)\]\(\s*(?:https?:\/\/|www\.)[^)]*\)/gi, "$1")
    .replace(/(?:https?:\/\/|www\.)[^\s<>{}\[\]"']+/gi, " ")
    .replace(/^\s{0,3}#{1,6}\s+/gm, "")
    .replace(/^\s*(?:[-*+]|\d+[.)])\s+/gm, "")
    .replace(/^\s*>\s*/gm, "")
    .replace(/\*\*([^*]+)\*\*|__([^_]+)__/g, (_match, a: string, b: string) => a || b)
    .replace(/(?<!\w)\*([^*\n]+)\*(?!\w)|(?<!\w)_([^_\n]+)_(?!\w)/g, (_match, a: string, b: string) => a || b)
    .replace(/`([^`]+)`/g, "$1")
    .replace(/<[^>]*>/g, " ")
    .replace(/\[\^?\d+\]|\[kaynak\s*\d+\]/gi, " ")
    .replace(/[*#`~_]+/g, " ")
    .replace(/\s+([,.;:!?])/g, "$1")
    .replace(/\s+/g, " ")
    .trim();
}

/** Split only on sentence/whitespace boundaries; never silently drop the tail. */
export function speechChunks(raw: string, max = 700): string[] {
  const text = normalizeSpeechText(raw);
  const result: string[] = [];
  let rest = text;
  while (rest.length > max) {
    const sentence = Math.max(rest.lastIndexOf(". ", max), rest.lastIndexOf("! ", max), rest.lastIndexOf("? ", max));
    const boundary = sentence >= Math.floor(max / 3) ? sentence + 1 : rest.lastIndexOf(" ", max);
    const length = boundary > 0 ? boundary : max;
    const chunk = rest.slice(0, length).trim();
    if (chunk) result.push(chunk);
    rest = rest.slice(length).trimStart();
  }
  if (rest.trim()) result.push(rest.trim());
  return result;
}

type AuraJarvisBridgeProps = {
  directive?: string;
  researchOutput?: unknown;
  requestId?: number;
  replyId?: string | null;
  onStatus?: (
    status: "processing" | "ready" | "speaking" | "error",
    errorMessage?: string,
    degraded?: boolean,
  ) => void;
  speakThroughSession?: (segments: AsyncIterable<string>, signal: AbortSignal) => Promise<boolean>;
  sessionActive?: boolean;
  enableSpeech?: boolean;
  shortReviewed?: boolean;
  preparedReviewedOutput?: { replyId: string; playback: OrderedAudioPlayback } | null;
  history?: Array<{ role: "user" | "assistant"; content: string }>;
  onDelta?: (delta: string, replyId: string | null) => void;
  onTurnEnd?: (replyId: string, outcome: ModelTurnOutcome) => void;
};

export default function AuraJarvisBridge({
  directive,
  researchOutput,
  requestId = 0,
  replyId = null,
  onStatus,
  speakThroughSession,
  sessionActive = false,
  enableSpeech = false,
  history = [],
  shortReviewed = false,
  preparedReviewedOutput,
  onDelta,
  onTurnEnd,
}: AuraJarvisBridgeProps) {
  const latest = useRef({ directive, researchOutput, onStatus, speakThroughSession, sessionActive, enableSpeech, shortReviewed, preparedReviewedOutput, history, onDelta, replyId, onTurnEnd });
  latest.current = { directive, researchOutput, onStatus, speakThroughSession, sessionActive, enableSpeech, shortReviewed, preparedReviewedOutput, history, onDelta, replyId, onTurnEnd };
  useEffect(() => {
    const { directive, researchOutput, onStatus, speakThroughSession, sessionActive, enableSpeech, shortReviewed, preparedReviewedOutput, history, onDelta, replyId, onTurnEnd } = latest.current;
    if (requestId <= 0 || !directive?.trim()) return;

    const abort = new AbortController();
    const speechAbort = new AbortController();
    const queue = new IncrementalSpeechQueue(text => speechChunks(text, 420));
    const stopSpeech = () => {
      queue.cancel();
      speechAbort.abort();
      playback.cancel();
    };
    let cancelled = false;
    const playback = shortReviewed && preparedReviewedOutput && preparedReviewedOutput.replyId === replyId
      ? preparedReviewedOutput.playback : new OrderedAudioPlayback();
    let settled = false;
    const settle = (outcome: ModelTurnOutcome) => {
      if (settled) return;
      settled = true;
      if (replyId) onTurnEnd?.(replyId, outcome);
    };
    const bargeIn = () => {
      cancelled = true;
      abort.abort();
      stopSpeech();
      settle("cancelled");
      onStatus?.("ready");
    };
    const mute = () => stopSpeech();
    window.addEventListener("aura:voice-barge-in", bargeIn);
    window.addEventListener("aura:voice-mute", mute);
    const run = async () => {
      onStatus?.("processing");
      let inferred = false;
      let completed = false;
      try {
        const isSpeechEnabled = () => !cancelled && latest.current.enableSpeech;
        let speechError: unknown = null;
        const speak = async () => {
          if (sessionActive && speakThroughSession) {
            if (!await speakThroughSession(queue, speechAbort.signal) && !speechAbort.signal.aborted) {
              throw new Error("Ses oturumu kapandı.");
            }
          } else {
            await playIncrementalSpeech(queue, synthesizeLocalSpeech, (audio, onStarted) => {
              const bytes = Uint8Array.from(atob(audio.audio_base64), ch => ch.charCodeAt(0));
              return playback.enqueue(new Blob([bytes], { type: audio.mime_type }), () => {
                if (speechAbort.signal.aborted || !isSpeechEnabled()) return;
                onStatus?.("speaking");
                onStarted();
              });
            }, speechAbort.signal, isSpeechEnabled);
          }
        };
        const speaking = enableSpeech && isSpeechEnabled() && !speechAbort.signal.aborted
          ? speak().catch(error => {
              speechError = error;
              stopSpeech();
            })
          : undefined;
        let shortSpeech = "";
        const accept = (delta: string) => {
          if (cancelled || !delta) return;
          if (delta.trim()) inferred = true;
          onDelta?.(delta, replyId);
          if (speaking && shortReviewed) shortSpeech += delta;
          else if (speaking) queue.push(delta);
        };
        let legacy = !enableSpeech && !shortReviewed;
        let truncated = false;
        if (!legacy) {
          try {
            const terminal = await streamAssistantResponse(directive.trim(), researchOutput, accept, abort.signal, history, shortReviewed);
            truncated = shortReviewed ? terminal.finish_reason !== "stop" : terminal.finish_reason === "length";
          } catch (error) {
            // Old Core can lack the streaming route. Never retry a rejected
            // model request or replay a turn after receiving any content.
            if (!shortReviewed && !cancelled && !inferred && error instanceof AuraApiError && [404, 405].includes(error.status)) {
              legacy = true;
            } else {
              throw error;
            }
          }
        }
        if (legacy && !cancelled) {
          const result = await respondAsAssistant(directive.trim(), researchOutput, history, abort.signal);
          if (cancelled) return;
          if (result.degraded) {
            onStatus?.("error", "LLM OFFLINE / DEGRADED", true);
            return;
          }
          accept(result.assistant_reply ?? "");
        }
        if (cancelled) return;
        const limitMessage = shortReviewed ? "Kısa yanıt yarıda kaldı. İstersen metni normal yanıt için yeniden gönder." : "Model yanıtı token sınırında kesildi. AURA_MAX_TOKENS değerini artırın.";
        if (!inferred) throw new Error(truncated ? limitMessage : "Yerel model boş yanıt üretti.");
        if (!truncated && shortSpeech) queue.push(shortSpeech);
        queue.finish({ truncated });
        await speaking;
        if (truncated) throw new Error(limitMessage);
        if (speechError && !cancelled) throw speechError;
        if (!cancelled) {
          completed = true;
          onStatus?.("ready");
        }
      } catch (error) {
        if (!cancelled) {
          const degraded = !inferred && error instanceof AuraApiError && error.status === 503;
          const message = degraded ? "LLM OFFLINE / DEGRADED" :
            error instanceof Error ? error.message : "Sesli yanıt başarısız oldu.";
          onStatus?.("error", message, degraded);
        }
      } finally {
        stopSpeech();
        settle(cancelled ? "cancelled" : completed ? "complete" : "failed");
        await playback.close().catch(() => undefined);
      }
    };
    void run();
    return () => {
      window.removeEventListener("aura:voice-barge-in", bargeIn);
      window.removeEventListener("aura:voice-mute", mute);
      cancelled = true;
      abort.abort();
      stopSpeech();
      settle("cancelled");
      void playback.close().catch(() => undefined);
    };
  }, [requestId]);

  return null;
}
