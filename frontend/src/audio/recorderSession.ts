import { CHUNK, MAX_EARLY_CHUNKS, SAMPLE_BYTES } from './format'
import type { capture } from './microphone'
import type { previewSocket } from './previewSocket'
import type { playReplay } from '../replay'

export class RecorderSession {
  ctx = new AudioContext()
  socket?: ReturnType<typeof previewSocket>
  mic?: Awaited<ReturnType<typeof capture>>
  player?: ReturnType<typeof playReplay>
  private stopping = false
  private released = false

  private early: ArrayBuffer[] = []

  audio(pcm: ArrayBuffer): boolean {
    if (this.released) return false
    if (this.socket) {
      this.socket.audio(pcm)
    } else {
      if (this.early.length >= MAX_EARLY_CHUNKS || pcm.byteLength > CHUNK * SAMPLE_BYTES) {
        this.release()
        return false
      }
      this.early.push(pcm)
    }
    return true
  }

  async initialize(connect: () => ReturnType<typeof previewSocket>, startMic?: () => ReturnType<typeof capture>) {
    await this.ctx.resume()
    if (this.stopping || this.released) return
    if (startMic) {
      const mic = await startMic()
      if (this.stopping || this.released || !mic) {
        mic?.dispose(false)
        return
      }
      this.mic = mic
    }
    this.socket = connect()
    for (const pcm of this.early) this.socket.audio(pcm)
    this.early = []
  }

  stop() {
    if (this.stopping || this.released) return
    this.stopping = true
    if (!this.socket) this.release()
    this.player?.stop()
    this.mic?.stop()
  }

  release(keep = false) {
    if (this.released) return
    this.released = true
    this.early = []
    const wav = this.mic?.dispose(keep)
    this.player?.dispose()
    this.player = this.mic = undefined
    if (this.ctx.state !== 'closed') void this.ctx.close()
    return wav
  }

  dispose() {
    this.release()
    this.socket?.close()
    this.socket = undefined
  }
}
