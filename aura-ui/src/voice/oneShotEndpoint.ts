/** A local acoustic pause detector, not speaker recognition or transcription. */
export function oneShotEndpoint() {
  let voiced = 0;
  let quiet = 0;
  let frames = 0;
  let heard = false;
  let terminal: "silence" | "no-input" | null = null;

  return {
    heard: () => heard,
    observe(packet: Float32Array) {
      if (terminal) return terminal;
      let sum = 0, squares = 0;
      for (const value of packet) {
        const sample = Number.isFinite(value) ? Math.min(1, Math.max(-1, value)) : 0;
        sum += sample;
        squares += sample * sample;
      }
      const average = sum / packet.length;
      const variance = squares / packet.length - average * average;
      // Use AC energy, so a constant offset is not treated as voice.
      const level = Math.sqrt(Math.max(0, variance));
      frames++;
      if (!heard) {
        voiced = level >= 0.015 ? voiced + 1 : 0;
        heard = voiced >= 3;
        if (!heard && frames >= 60) terminal = "no-input"; // ≈6 seconds without acoustic input
      } else {
        quiet = level < 0.008 ? quiet + 1 : 0;
        if (quiet >= 9) terminal = "silence"; // ≈0.9 seconds of consecutive quiet
      }
      return terminal;
    },
  };
}
