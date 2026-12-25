export type VoiceVisualState = "idle" | "listening" | "processing" | "speaking";

function clamp(value: number): number {
  return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0;
}

/** Planned tasks/voice configuration are not proof of microphone or output activity. */
export function voiceVisualState(evidence: {
  playback: boolean;
  playbackLevel: number;
  microphone: boolean;
  microphoneLevel: number;
  waiting: boolean;
}): { state: VoiceVisualState; level: number } {
  if (evidence.playback) return { state: "speaking", level: clamp(evidence.playbackLevel) };
  if (evidence.waiting) return { state: "processing", level: 0 };
  if (evidence.microphone) return { state: "listening", level: clamp(evidence.microphoneLevel) };
  return { state: "idle", level: 0 };
}

export const PLAYBACK_ACTIVITY_EVENT = "aura:playback-activity";
export interface PlaybackActivity {
  id: number;
  active: boolean;
}

export class PlaybackActivityTracker {
  private active = new Set<number>();

  update(detail: PlaybackActivity): boolean {
    if (Number.isSafeInteger(detail?.id) && typeof detail.active === "boolean") {
      if (detail.active) this.active.add(detail.id);
      else this.active.delete(detail.id);
    }
    return this.active.size !== 0;
  }
}
