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

  stop() {
    if (this.stopping || this.released) return
    this.stopping = true
    this.player?.stop()
    this.mic?.stop()
  }

  release(keep = false) {
    if (this.released) return
    this.released = true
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
