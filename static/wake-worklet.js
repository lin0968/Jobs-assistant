// Wake-word audio tap (AudioWorklet): downsample the microphone to 16 kHz mono int16 and post ~100 ms frames.
// Runs only while the assistant is busy (music / speaking); app.js connects it then and disconnects it after.
"use strict";
class WakeTap extends AudioWorkletProcessor {
  constructor() {
    super();
    this.ratio = sampleRate / 16000;      // sampleRate: the AudioContext rate (global in the worklet scope)
    this.pos = 0;                         // fractional read position for the averaging decimator
    this.acc = 0; this.n = 0;
    this.out = new Int16Array(1600); this.len = 0;
  }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) {
      this.acc += ch[i]; this.n += 1; this.pos += 1;
      if (this.pos >= this.ratio) {        // box filter over the samples of one output period, then decimate
        this.pos -= this.ratio;
        const v = Math.max(-1, Math.min(1, this.acc / this.n));
        this.out[this.len++] = v < 0 ? v * 0x8000 : v * 0x7fff;
        this.acc = 0; this.n = 0;
        if (this.len === this.out.length) {
          this.port.postMessage(this.out.buffer, [this.out.buffer]);
          this.out = new Int16Array(1600); this.len = 0;
        }
      }
    }
    return true;
  }
}
registerProcessor("vv-wake-tap", WakeTap);
