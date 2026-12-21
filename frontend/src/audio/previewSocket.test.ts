import { afterEach, expect, test, vi } from 'vitest'
import { previewSocket } from './previewSocket'
import { recordingWav } from '../recording'
import { RATE, SAMPLE_BYTES } from './format'

import { requestPasscode } from '../passcode'

vi.mock('../passcode', () => ({ getPasscode: () => 'test', requestPasscode: vi.fn() }))

class Socket {
  static OPEN = 1
  static latest: Socket
  readyState = Socket.OPEN
  send = vi.fn()
  close = vi.fn()
  onopen?: () => void
  onmessage?: (message: {data: string}) => void
  constructor() { Socket.latest = this }
  receive(type: string) { this.onmessage?.({ data: JSON.stringify({ type }) }) }
}

afterEach(() => vi.unstubAllGlobals())

function connect() {
  vi.stubGlobal('WebSocket', Socket)
  vi.stubGlobal('location', { protocol: 'http:', host: 'localhost' })
  const event = vi.fn()
  const client = previewSocket(event, vi.fn())
  const ws = Socket.latest
  ws.onopen?.()
  return { client, ws, event }
}

test('buffers audio until ready, then closes only after done', () => {
  const { client, ws } = connect()
  const chunk = new ArrayBuffer(8)
  client.audio(chunk)
  expect(ws.send).toHaveBeenCalledTimes(1)
  expect(JSON.parse(ws.send.mock.calls[0][0])).toEqual({ type: 'start', passcode: 'test', mode: 'features' })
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
test('rejected passcodes prompt again without sending microphone audio', () => {
  const { client, ws } = connect()
  client.audio(new ArrayBuffer(8))
  ws.onmessage?.({ data: JSON.stringify({ type: 'error', code: 'passcode' }) })
  expect(requestPasscode).toHaveBeenCalledOnce()
  expect(ws.send).toHaveBeenCalledTimes(1)
})
