type SpeechResult<T> = { ok: true; audio: T } | { ok: false; error: unknown };

/** Generate the next segment only after current audio starts, never more than one ahead. */
export async function playWithOneSpeechAhead<T>(
  segments: readonly string[],
  synthesize: (text: string, signal: AbortSignal) => Promise<T>,
  play: (audio: T, onStarted: () => void) => Promise<void>,
  signal: AbortSignal,
  isEnabled: () => boolean,
): Promise<void> {
  const active = () => !signal.aborted && isEnabled();
  const begin = (segment: string): Promise<SpeechResult<T>> => Promise.resolve()
    .then(() => {
      if (!active()) throw new Error("Ses sırası durduruldu.");
      return synthesize(segment, signal);
    })
    .then(audio => ({ ok: true as const, audio }), error => ({ ok: false as const, error }));

  let next: Promise<SpeechResult<T>> | undefined;
  for (let at = 0; at < segments.length && active(); at++) {
    const current = await (next ?? begin(segments[at]));
    next = undefined;
    if (!active()) return;
    if (current.ok === false) throw current.error;
    const following = segments[at + 1];
    let playing = true;
    try {
      await play(current.audio, () => {
        if (playing && following !== undefined && !next && active()) next = begin(following);
      });
    } finally {
      playing = false;
    }
  }
}
