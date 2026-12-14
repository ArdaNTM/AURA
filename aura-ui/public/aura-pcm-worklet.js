/* Zero-output acoustic capture. Packets always contain 100 ms of mono 16 kHz
 * float PCM, regardless of the native AudioContext rate. Explicit microphone
 * consent and the authenticated speech endpoint are handled by the caller.
 */
const wireRate = 16000;
const packetSamples = 1600;
const phases = 128;

class AuraPCMProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Float32Array(packetSamples);
    this.position = 0;
    this.rate = sampleRate;
    if (!Number.isInteger(this.rate) || this.rate < wireRate || this.rate > 192000) {
      throw new Error("Unsupported acoustic capture sample rate");
    }
    if (this.rate === wireRate) return;

    // A windowed-sinc low-pass before decimation suppresses out-of-band audio
    // that would otherwise reflect into the wake/ASR speech band. Keep history
    // and fractional phase across worklet blocks, independently of block size.
    this.half = Math.ceil(this.rate / 1000);
    this.history = new Float32Array(this.half * 2 + 1);
    this.writeIndex = 0;
    this.inputCount = 0;
    this.center = 0;
    this.phase = 0;
    this.kernels = [];
    const cutoff = 7200 / this.rate;
    for (let phase = 0; phase < phases; phase++) {
      const weights = new Float32Array(this.history.length);
      const fraction = phase / phases;
      let sum = 0;
      for (let tap = -this.half; tap <= this.half; tap++) {
        const offset = tap - fraction;
        if (Math.abs(offset) > this.half) continue;
        const x = 2 * Math.PI * cutoff * offset;
        const window = 0.42 + 0.5 * Math.cos(Math.PI * offset / this.half)
          + 0.08 * Math.cos(2 * Math.PI * offset / this.half);
        const weight = 2 * cutoff * (x === 0 ? 1 : Math.sin(x) / x) * window;
        weights[tap + this.half] = weight;
        sum += weight;
      }
      for (let index = 0; index < weights.length; index++) weights[index] /= sum;
      this.kernels.push(weights);
    }
  }

  emit(value) {
    this.samples[this.position++] = Math.max(-1, Math.min(1, value));
    if (this.position === packetSamples) {
      const buffer = this.samples.buffer;
      this.port.postMessage(buffer, [buffer]);
      this.samples = new Float32Array(packetSamples);
      this.position = 0;
    }
  }

  process(inputs) {
    const channel = inputs[0]?.[0];
    if (!channel) return true;
    if (this.rate === wireRate) {
      for (let index = 0; index < channel.length; index++) this.emit(channel[index]);
      return true;
    }

    const history = this.history;
    for (let index = 0; index < channel.length; index++) {
      history[this.writeIndex] = channel[index];
      if (++this.writeIndex === history.length) this.writeIndex = 0;
      // The oldest slot corresponds to center - half, including zero-padding
      // before the very first input frame. Only evaluate after enough input.
      if (this.inputCount++ !== this.center + this.half) continue;
      const kernel = this.kernels[Math.floor(this.phase * phases / wireRate)];
      let slot = this.writeIndex;
      let value = 0;
      for (let tap = 0; tap < kernel.length; tap++) {
        value += history[slot] * kernel[tap];
        if (++slot === history.length) slot = 0;
      }
      this.emit(value);
      this.phase += this.rate;
      this.center += Math.floor(this.phase / wireRate);
      this.phase %= wireRate;
    }
    return true;
  }
}
registerProcessor("aura-pcm-processor", AuraPCMProcessor);
