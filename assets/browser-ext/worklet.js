// 每 0.1 秒（1600 點）送一包 16 位元 PCM
class Pcm extends AudioWorkletProcessor {
  constructor() { super(); this.buf = new Int16Array(1600); this.n = 0; }
  process(inputs) {
    const x = inputs[0][0];
    for (let i = 0; i < 128; i++) {
      const v = x ? Math.max(-1, Math.min(1, x[i])) : 0;
      this.buf[this.n++] = v * 32767;
      if (this.n === 1600) {
        this.port.postMessage(this.buf.buffer, [this.buf.buffer]);
        this.buf = new Int16Array(1600);
        this.n = 0;
      }
    }
    return true;
  }
}
registerProcessor("pcm", Pcm);
