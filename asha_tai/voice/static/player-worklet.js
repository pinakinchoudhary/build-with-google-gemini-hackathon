// Playback of 24 kHz Int16 PCM via a ring buffer. {cmd:"flush"} drops everything queued
// (used the instant the server reports an interruption).
class PlayerProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.size = 24000 * 120;
    this.buf = new Float32Array(this.size);
    this.w = 0;
    this.r = 0;
    this.wasPlaying = false;
    this.port.onmessage = (e) => {
      const d = e.data;
      if (d && d.cmd === "flush") {
        this.r = this.w;
        return;
      }
      const pcm = new Int16Array(d);
      for (let i = 0; i < pcm.length; i++) {
        this.buf[this.w] = pcm[i] / 32768;
        this.w = (this.w + 1) % this.size;
        if (this.w === this.r) this.r = (this.r + 1) % this.size; // overwrite oldest
      }
    };
  }
  process(_inputs, outputs) {
    const out = outputs[0][0];
    let played = false;
    for (let i = 0; i < out.length; i++) {
      if (this.r !== this.w) {
        out[i] = this.buf[this.r];
        this.r = (this.r + 1) % this.size;
        played = true;
      } else out[i] = 0;
    }
    if (played !== this.wasPlaying) {
      this.wasPlaying = played;
      this.port.postMessage({ playing: played });
    }
    return true;
  }
}
registerProcessor("player-processor", PlayerProcessor);
