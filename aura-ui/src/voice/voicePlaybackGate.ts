/** Bind each audio event to a browser request in the currently active local session. */
export class VoicePlaybackGate {
  private pending = new Map<string, string>();

  allow(session: string, playback: string): void {
    this.pending.set(playback, session);
    if (this.pending.size > 64) this.pending.delete(this.pending.keys().next().value!);
  }

  reject(playback: string): void { this.pending.delete(playback); }

  take(activeSession: string | null, eventSession: unknown, playback: unknown): boolean {
    if (!activeSession || eventSession !== activeSession || typeof playback !== "string" ||
        this.pending.get(playback) !== activeSession) return false;
    this.pending.delete(playback);
    return true;
  }

  clear(): void { this.pending.clear(); }
}
