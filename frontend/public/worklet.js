// Microphone -> 16 kHz mono 16-bit PCM, sent to the page in 100 ms pieces.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;
    this.position = 0;
    this.out = new Int16Array(1600);
    this.filled = 0;
  }
  process(inputs) {
    const input = inputs[0] && inputs[0][0];
    if (!input) return true;
    // Linear resampling is enough for speech going to a recogniser.
    while (this.position < input.length) {
      const index = Math.floor(this.position);
      const next = Math.min(index + 1, input.length - 1);
      const sample = input[index] + (input[next] - input[index]) * (this.position - index);
      this.out[this.filled++] = Math.max(-1, Math.min(1, sample)) * 32767;
      if (this.filled === this.out.length) {
        this.port.postMessage(this.out.buffer.slice(0));
        this.filled = 0;
      }
      this.position += this.ratio;
    }
    this.position -= input.length;
    return true;
  }
}
registerProcessor("capture", Capture);
