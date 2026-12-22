import { CHUNK, RATE, SAMPLE_BYTES, samplesToMs } from './format'
import { recordingWav } from '../recording'

export function micError(error: unknown): string {
  const name = error instanceof DOMException ? error.name : ''
  if (name === 'NotAllowedError') return 'Microphone access was blocked. Allow it and try again.'
  if (name === 'NotFoundError') return 'No microphone was found.'
  return 'Could not start the microphone.'
}

interface CaptureEvents {
  audio: (pcm: ArrayBuffer, elapsed: number, level: number) => void
  finish: () => void
  failed: (message: string) => void
}

export async function capture(ctx: AudioContext, events: CaptureEvents) {
  await ctx.audioWorklet.addModule('/pcm-worklet.js')
  const closed = () => ctx.state === 'closed'
  if (closed()) return
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: false },
  })
  const stopTracks = () => stream.getTracks().forEach(track => track.stop())
  // Permission prompts may outlive the page.
  if (closed()) {
    stopTracks()
    return
  }
  try {
    const node = new AudioWorkletNode(ctx, 'pcm-worklet', {
      channelCount: 1, channelCountMode: 'explicit',
      processorOptions: { rate: RATE, chunk: CHUNK },
    })
    const lowCut = ctx.createBiquadFilter()
    lowCut.type = 'highpass'
    lowCut.frequency.value = 75
    lowCut.Q.value = -3
    ctx.createMediaStreamSource(stream).connect(lowCut).connect(node)
    node.connect(ctx.destination)

    const chunks: ArrayBuffer[] = []
    let samples = 0
    node.port.onmessage = ({ data }) => {
      if (data === 'flushed') return events.finish()
      const { pcm, level } = data
      chunks.push(pcm)
      samples += pcm.byteLength / SAMPLE_BYTES
      events.audio(pcm, samplesToMs(samples), level)
    }
    const lost = () => events.failed('Microphone disconnected.')
    const failed = () => events.failed('Audio processing stopped unexpectedly.')
    for (const track of stream.getAudioTracks()) track.addEventListener('ended', lost)
    node.addEventListener('processorerror', failed)
    return {
      stop: () => node.port.postMessage('flush'),
      dispose(keep: boolean) {
        node.removeEventListener('processorerror', failed)
        for (const track of stream.getAudioTracks()) track.removeEventListener('ended', lost)
        node.port.onmessage = null
        node.disconnect()
        stopTracks()
        const wav = keep && chunks.length ? recordingWav(chunks) : undefined
        chunks.length = 0
        return wav
      },
    }
  } catch (error) {
    stopTracks()
    throw error
  }
}
