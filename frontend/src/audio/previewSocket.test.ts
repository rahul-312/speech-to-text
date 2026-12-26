import { afterEach, expect, test, vi } from 'vitest'
import { previewSocket } from './previewSocket'
import { recordingWav } from '../recording'
import { RATE, SAMPLE_BYTES } from './format'

class Socket {
  static OPEN = 1
  static latest: Socket
  bufferedAmount = 0
  readyState = Socket.OPEN
  send = vi.fn()
  close = vi.fn()
  onopen?: () => void
  onclose?: () => void
  onmessage?: (message: {data: string}) => void
  constructor() { Socket.latest = this }
  receive(type: string) { this.onmessage?.({ data: JSON.stringify({ type }) }) }
}

afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals() })

function connect(mode: 'features' | 'transcribe' = 'features') {
  vi.stubGlobal('WebSocket', Socket)
  vi.stubGlobal('location', { protocol: 'http:', host: 'localhost' })
  const event = vi.fn()
  const onClose = vi.fn()
  const client = previewSocket(event, onClose, mode)
  const ws = Socket.latest
  ws.onopen?.()
  return { client, ws, event, onClose }
}

test('transcription delivers interim and final text without requiring preview sample counts', () => {
  const { client, ws, event } = connect('transcribe')
  expect(JSON.parse(ws.send.mock.calls[0][0]).mode).toBe('transcribe')
  ws.receive('ready')
  client.audio(new ArrayBuffer(8))
  const interim = { type: 'interim', text: 'आज' }
  const final = { type: 'final', segment: { id: 1, seq: 1, text: 'आज meeting है' } }
  for (const message of [interim, final]) {
    ws.onmessage?.({ data: JSON.stringify(message) })
    expect(event).toHaveBeenLastCalledWith(message)
  }
  client.stop()
  ws.onmessage?.({ data: JSON.stringify({ type: 'done', status: 'completed', id: 't' }) })
  expect(event).toHaveBeenLastCalledWith({ type: 'done', status: 'completed', id: 't' })
})

test('buffers audio until ready, then closes only after done', () => {
  const { client, ws } = connect()
  const chunk = new ArrayBuffer(8)
  client.audio(chunk)
  expect(ws.send).toHaveBeenCalledTimes(1)
  expect(JSON.parse(ws.send.mock.calls[0][0])).toEqual({ type: 'start', mode: 'features' })
  ws.receive('ready')
  client.pause()
  client.stop()
  expect(ws.send.mock.calls.slice(1)).toEqual([[chunk], ['{"type":"pause"}'], ['{"type":"stop"}']])
  expect(ws.close).not.toHaveBeenCalled()
  ws.receive('done')
  expect(ws.close).toHaveBeenCalledWith(1000)
})

test('fails without uploading buffered audio if authentication takes too long', () => {
  const { client, ws, event } = connect()
  for (let i = 0; i < 151; i++) client.audio(new ArrayBuffer(2))
  expect(event).toHaveBeenCalledWith(expect.objectContaining({ type: 'error' }))
  expect(ws.send).toHaveBeenCalledTimes(1)
  expect(ws.close).toHaveBeenCalledOnce()
})

test('temporary playback uses the shared PCM format and retains the final samples', async () => {
  const samples = new Int16Array([-42, 0, 42])
  const bytes = await recordingWav([samples.buffer]).arrayBuffer()
  const header = new DataView(bytes)
  expect(header.getUint32(24, true)).toBe(RATE)
  expect(header.getUint32(28, true)).toBe(RATE * SAMPLE_BYTES)
  expect(header.getUint32(40, true)).toBe(samples.byteLength)
  expect(new Int16Array(bytes, 44)).toEqual(samples)
})
test('session expiry prompts again without sending microphone audio', () => {
  const dispatchEvent = vi.fn()
  vi.stubGlobal('window', { dispatchEvent })
  const { client, ws } = connect()
  client.audio(new ArrayBuffer(8))
  ws.onmessage?.({ data: JSON.stringify({ type: 'error', code: 'session' }) })
  expect(dispatchEvent).toHaveBeenCalledOnce()
  expect(ws.send).toHaveBeenCalledTimes(1)
})

test.each(['connecting', 'stopping'])('times out while %s even without PCM', phase => {
  vi.useFakeTimers()
  const { client, ws, event, onClose } = connect()
  if (phase === 'stopping') {
    ws.receive('ready')
    client.stop()
  }
  vi.advanceTimersByTime(15001)
  expect(onClose).toHaveBeenCalledOnce()
  expect(event).toHaveBeenLastCalledWith(expect.objectContaining({ type: 'error' }))
  expect(ws.close).toHaveBeenCalledOnce()
  ws.receive('ready')
  client.audio(new ArrayBuffer(2))
  expect(ws.send).toHaveBeenCalledTimes(phase === 'connecting' ? 1 : 2)
})

test('closes on malformed responses or excessive network backlog', () => {
  for (const malformed of [true, false]) {
    const { client, ws, event } = connect()
    ws.receive('ready')
    if (malformed) ws.onmessage?.({ data: '{' })
    else {
      ws.bufferedAmount = 1_000_000
      client.audio(new ArrayBuffer(3200))
    }
    expect(event).toHaveBeenLastCalledWith(expect.objectContaining({ type: 'error' }))
    expect(ws.close).toHaveBeenCalledOnce()
    expect(ws.send).toHaveBeenCalledOnce()
  }
})

test.each([1600, 1601])('checks the acknowledged tail of a 1601-sample stream (%i)', samples => {
  const { client, ws, event } = connect()
  ws.receive('ready')
  client.audio(new ArrayBuffer(3200))
  client.audio(new ArrayBuffer(2))
  client.stop()
  client.stop()
  expect(ws.send).toHaveBeenCalledTimes(4)
  ws.onmessage?.({ data: JSON.stringify({ type: 'done', status: 'completed', samples }) })
  expect(event.mock.lastCall?.[0].type).toBe(samples === 1601 ? 'done' : 'error')
  expect(ws.close).toHaveBeenCalledOnce()
})

test('a rejected handshake rechecks the current session', async () => {
  const dispatchEvent = vi.fn()
  vi.stubGlobal('window', { dispatchEvent })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ username: null })))
  const { ws, onClose } = connect()
  ws.onclose?.()
  expect(onClose).toHaveBeenCalledOnce()
  await vi.waitFor(() => expect(dispatchEvent).toHaveBeenCalledOnce())
})
