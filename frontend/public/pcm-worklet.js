// Convert to 16 kHz PCM without raising the room noise between words.
const SILENCE = new Float32Array(128)

class PcmWorklet extends AudioWorkletProcessor {
  constructor({ processorOptions }) {
    super()
    this.ratio = sampleRate / processorOptions.rate
    this.sum = 0
    this.weight = 0
    this.out = new Int16Array(processorOptions.chunk)
    this.n = 0
    this.level = 0
    this.port.onmessage = () => {
      if (this.n) this.emit()
      this.port.postMessage('flushed')
    }
  }

  process(inputs) {
    const input = inputs[0][0] ?? SILENCE // keep the clock running when a source is idle
    for (const sample of input) {
      let left = 1 // share of this input sample still to be consumed
      while (this.weight + left >= this.ratio) {
        const take = this.ratio - this.weight
        this.push((this.sum + sample * take) / this.ratio)
        left -= take
        this.sum = 0
        this.weight = 0
      }
      this.sum += sample * left
      this.weight += left
    }
    return true
  }

  push(value) {
    const v = Math.max(-1, Math.min(1, value))
    this.level = Math.max(this.level, Math.abs(v))
    this.out[this.n++] = v < 0 ? v * 0x8000 : v * 0x7fff
    if (this.n === this.out.length) this.emit()
  }

  emit() {
    const pcm = this.out.slice(0, this.n).buffer
    this.port.postMessage({ pcm, level: this.level }, [pcm])
    this.n = 0
    this.level = 0
  }
}
registerProcessor('pcm-worklet', PcmWorklet)
