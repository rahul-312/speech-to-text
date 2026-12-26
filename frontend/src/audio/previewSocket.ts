import { api, SESSION_EXPIRED } from '../api'
import type { ServerEvent } from '../recorderState'
import { MAX_EARLY_CHUNKS, CHUNK, SAMPLE_BYTES } from './format'

export type Language = 'auto' | 'hi' | 'en'

// Capture can begin before the server has authenticated the session.
export function previewSocket(
  onEvent: (event: ServerEvent) => void,
  onClose: () => void,
  mode: 'features' | 'transcribe' = 'features',
  language: Language = 'auto',
) {
  const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
  const ws = new WebSocket(`${scheme}://${location.host}/ws/transcribe`)
  let early: ArrayBuffer[] | null = []
  let sent = 0
  let stopping = false
  let limited = false
  let closed = false
  function sendAudio(pcm: ArrayBuffer) {
    ws.send(pcm)
    sent += pcm.byteLength / SAMPLE_BYTES
  }
  let timer = setTimeout(() => fail('Server took too long to connect. Please retry.'), 15000)
  const close = () => {
    if (closed) return
    closed = true
    clearTimeout(timer)
    early = null
    ws.close(1000)
  }
  function fail(message: string) {
    onEvent({ type: 'error', message })
    close()
    // The TCP close handshake may stall. Release capture immediately.
    ws.onclose = null
    onClose()
  }
  const control = (type: 'pause' | 'stop') => {
    if (closed || stopping || ws.readyState !== WebSocket.OPEN) return
    ws.send(JSON.stringify({ type }))
    if (type === 'stop') {
      stopping = true
      clearTimeout(timer)
      timer = setTimeout(() => fail('Server took too long to finish.'), 15000)
    }
  }
  ws.onopen = () => ws.send(JSON.stringify({
    type: 'start', mode, language: mode === 'transcribe' ? language : undefined,
  }))
  ws.onclose = () => {
    if (!closed && early) {
      void api.session().then(({ username }) => {
        if (!username) window.dispatchEvent(new Event(SESSION_EXPIRED))
      }).catch(() => {}) // The close callback reports network failures.
    }
    closed = true
    early = null
    clearTimeout(timer)
    onClose()
  }
  ws.onmessage = ({ data }) => {
    if (closed) return
    let event: ServerEvent
    try {
      event = JSON.parse(data)
      if (!event || typeof event.type !== 'string') throw new Error()
    } catch {
      return fail('Invalid server response.')
    }
    if (event.type === 'error' && event.code === 'session')
      window.dispatchEvent(new Event(SESSION_EXPIRED))
    if (event.type === 'ready' && early) {
      clearTimeout(timer)
      for (const chunk of early) sendAudio(chunk)
      early = null
    }
    if (event.type === 'limit') limited = true
    if (mode === 'features' && event.type === 'done' && stopping && !limited && event.status === 'completed' && event.samples !== sent)
      return fail('The server did not confirm all audio samples.')
    onEvent(event)
    if (event.type === 'done') close()
  }
  return {
    close,
    pause: () => control('pause'),
    stop: () => control('stop'),
    audio(pcm: ArrayBuffer) {
      if (closed || stopping) return
      if (ws.bufferedAmount > MAX_EARLY_CHUNKS * CHUNK * SAMPLE_BYTES)
        return fail('Network too slow to stream audio.')
      if (!early) {
        if (ws.readyState === WebSocket.OPEN) sendAudio(pcm)
      } else if (early.length < MAX_EARLY_CHUNKS) {
        early.push(pcm)
      } else {
        fail('Server took too long to connect. Please retry.')
      }
    },
  }
}
