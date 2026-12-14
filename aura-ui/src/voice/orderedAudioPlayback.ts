import { createSpectrumPublisher } from "./audioSpectrum.ts";

// Web Audio analyser detection, not a physical speaker measurement.
const OUTPUT_SIGNAL_RMS = 0.003;
/** Cancellable, ordered Web Audio playback for generated local speech chunks. */
export class OrderedAudioPlayback {
  private context: AudioContext | null = null;
  private tail: Promise<void> = Promise.resolve();
  private generation = 0;
  private current: AudioBufferSourceNode | null = null;

  private async audioContext(): Promise<AudioContext> {
    if (!this.context || this.context.state === "closed") this.context = new AudioContext();
    if (this.context.state === "suspended") await this.context.resume();
    return this.context;
  }

  async prepare(): Promise<void> { await this.audioContext(); }

  enqueue(blob: Blob, onStart?: () => void, rate = 1, onOutputSignal?: () => void): Promise<void> {
    const generation = this.generation;
    const job = async () => {
      if (generation !== this.generation) return;
      const context = await this.audioContext();
      const data = await blob.arrayBuffer();
      const decoded = await context.decodeAudioData(data.slice(0));
      if (generation !== this.generation) return;
      await new Promise<void>((resolve, reject) => {
        const source = context.createBufferSource();
        this.current = source;
        source.buffer = decoded;
        source.playbackRate.value = Number.isFinite(rate) ? Math.min(1.25, Math.max(0.75, rate)) : 1;
        const analyser = context.createAnalyser();
        analyser.fftSize = 256;
        source.connect(analyser);
        analyser.connect(context.destination);
        const samples = new Float32Array(analyser.fftSize);
        const publishSpectrum = createSpectrumPublisher(analyser, "playback");
        let frame = 0;
        let outputSignalSeen = false;
        const level = () => {
          if (generation !== this.generation || this.current !== source) return;
          analyser.getFloatTimeDomainData(samples);
          publishSpectrum();
          const rms = Math.sqrt(samples.reduce((sum, v) => sum + v * v, 0) / samples.length);
          if (!outputSignalSeen && rms >= OUTPUT_SIGNAL_RMS) {
            outputSignalSeen = true;
            onOutputSignal?.();
          }
          window.dispatchEvent(new CustomEvent("aura:audio-energy", { detail: Math.min(1, rms * 5) }));
          frame = requestAnimationFrame(level);
        };
        source.onended = () => {
          cancelAnimationFrame(frame);
          source.disconnect(); analyser.disconnect();
          if (this.current === source) this.current = null;
          window.dispatchEvent(new CustomEvent("aura:audio-energy", { detail: 0 }));
          resolve();
        };
        try { source.start(); onStart?.(); level(); } catch (error) { source.onended = null; source.disconnect(); analyser.disconnect(); this.current = null; reject(error); }
      });
    };
    this.tail = this.tail.then(job, job);
    return this.tail;
  }

  cancel(): void {
    this.generation += 1;
    if (this.current) {
      try { this.current.stop(); } catch { /* already stopped */ }
      this.current = null;
    }
    this.tail = Promise.resolve();
  }

  async close(): Promise<void> {
    this.cancel();
    if (this.context && this.context.state !== "closed") await this.context.close();
    this.context = null;
  }
}
