import { getPasscode, requestPasscode } from '../passcode'
import type { ServerEvent } from '../recorderState'
import { CHUNK_MS } from './format'

const MAX_EARLY_CHUNKS = 15000 / CHUNK_MS

// Capture can begin before the server has authenticated the session.
export function previewSocket(onEvent: (event: ServerEvent) => void, onClose: () => void) {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  const ws = new WebSocket(`${scheme}://${location.host}/ws/transcribe`)
  let early: ArrayBuffer[] | null = []
  const close = () => {
    early = null
    ws.close(1000)
  }
  const control = (type: 'pause' | 'stop') => {
    if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type }))
  }
  ws.onopen = () => ws.send(JSON.stringify({ type: 'start', passcode: getPasscode(), mode: 'features' }))
  ws.onclose = onClose
  ws.onmessage = ({ data }) => {
    const event = JSON.parse(data) as ServerEvent
    if (event.type === 'error' && event.code === 'passcode')
      requestPasscode()
    if (event.type === 'ready' && early) {
      for (const chunk of early) ws.send(chunk)
      early = null
    }
    onEvent(event)
    if (event.type === 'done') close()
  }
  return {
    close,
    pause: () => control('pause'),
    stop: () => control('stop'),
    audio(pcm: ArrayBuffer) {
      if (!early) {
        if (ws.readyState === WebSocket.OPEN) ws.send(pcm)
      } else if (early.length < MAX_EARLY_CHUNKS) {
        early.push(pcm)
      } else {
        onEvent({ type: 'error', message: 'Server took too long to connect. Please retry.' })
        close()
      }
    },
  }
}
