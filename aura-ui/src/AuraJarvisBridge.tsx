import { useEffect, useRef } from "react";

import { AssistantStreamError, streamAssistantResponse, synthesizeLocalSpeech, type ChatEvidence } from "./api/client";
import { OrderedAudioPlayback } from "./voice/orderedAudioPlayback";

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
  taskEvidenceId?: string;
  replyId: string | null;
  onPreview: (id: string, update: "connecting" | "waiting" | "delta", text?: string) => void;
  onComplete: (id: string, text: string, evidence?: ChatEvidence) => void;
  onInterrupted: (id: string, message: string) => void;
  requestId?: number;
  onStatus?: (
    status: "processing" | "ready" | "speaking" | "error",
    errorMessage?: string,
    degraded?: boolean,
  ) => void;
  speakThroughSession?: (text: string) => Promise<boolean>;
  sessionActive?: boolean;
  enableSpeech?: boolean;
  history?: Array<{ role: "user" | "assistant"; content: string }>;
};

export default function AuraJarvisBridge({
  directive,
  researchOutput,
  taskEvidenceId,
  replyId, onPreview, onComplete, onInterrupted,
  requestId = 0,
  onStatus,
  speakThroughSession,
  sessionActive = false,
  enableSpeech = false,
  history = [],
}: AuraJarvisBridgeProps) {
  const latest = useRef({ directive, researchOutput, taskEvidenceId, replyId, onPreview, onComplete, onInterrupted, onStatus, speakThroughSession, sessionActive, enableSpeech, history });
  latest.current = { directive, researchOutput, taskEvidenceId, replyId, onPreview, onComplete, onInterrupted, onStatus, speakThroughSession, sessionActive, enableSpeech, history };
  useEffect(() => {
    const { directive, researchOutput, taskEvidenceId, replyId, onPreview, onComplete, onInterrupted, onStatus, speakThroughSession, sessionActive, enableSpeech, history } = latest.current;
    if (requestId <= 0 || !directive?.trim() || !replyId) return;

    const abort = new AbortController();
    let cancelled = false;
    let inferred = false;
    const deadline = AbortSignal.timeout(180_000);
    const playback = new OrderedAudioPlayback();
    const bargeIn = () => {
      if (cancelled) return;
      cancelled = true;
      if (!inferred) onInterrupted(replyId, "Yanıtı durdurdun. Yarım yanıt geçmişe eklenmedi.");
      abort.abort();
      playback.cancel();
      onStatus?.("ready");
    };
    const mute = () => playback.cancel();
    window.addEventListener("aura:voice-barge-in", bargeIn);
    window.addEventListener("aura:voice-mute", mute);
    const run = async () => {
      onStatus?.("processing");
      onPreview(replyId, "connecting");
      try {
        const result = await streamAssistantResponse(directive.trim(), {
          researchOutput, history, taskEvidenceId, signal: AbortSignal.any([abort.signal, deadline]),
          onDelta: text => { if (!cancelled) onPreview(replyId, "delta", text); },
          onWaiting: () => { if (!cancelled) onPreview(replyId, "waiting"); },
        });
        if (cancelled) return;
        inferred = true;
        onComplete(replyId, result.text, result.evidence);
        if (enableSpeech && latest.current.enableSpeech) {
          for (const segment of speechChunks(result.text, 420)) {
            if (cancelled) return;
            if (!latest.current.enableSpeech) break;
            if (sessionActive && speakThroughSession) {
              if (!await speakThroughSession(segment)) throw new Error("Ses oturumu kapandı.");
            } else {
              const audio = await synthesizeLocalSpeech(segment, abort.signal);
              if (cancelled) return;
              if (!latest.current.enableSpeech) break;
              const bytes = Uint8Array.from(atob(audio.audio_base64), ch => ch.charCodeAt(0));
              await playback.enqueue(new Blob([bytes], { type: audio.mime_type }), () => onStatus?.("speaking"));
            }
          }
        }
        if (!cancelled) onStatus?.("ready");
      } catch (error) {
        if (!cancelled) {
          const degraded = !inferred && error instanceof AssistantStreamError && error.degraded;
          const message = !inferred && deadline.aborted ? "Yanıt zaman aşımına uğradı; geçmişe eklenmedi."
            : error instanceof Error ? error.message : "AURA yanıtı tamamlanamadı.";
          if (!inferred) onInterrupted(replyId, message);
          onStatus?.("error", message, degraded);
        }
      } finally {
        window.removeEventListener("aura:voice-barge-in", bargeIn);
        window.removeEventListener("aura:voice-mute", mute);
        await playback.close().catch(() => undefined);
      }
    };
    void run();
    return () => {
      window.removeEventListener("aura:voice-barge-in", bargeIn);
      window.removeEventListener("aura:voice-mute", mute);
      cancelled = true;
      abort.abort();
      playback.cancel();
      void playback.close().catch(() => undefined);
    };
  }, [requestId]);

  return null;
}
