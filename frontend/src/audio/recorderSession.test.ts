import { afterEach, expect, test, vi } from 'vitest'
import { RecorderSession } from './recorderSession'
import { CHUNK, MAX_EARLY_CHUNKS, SAMPLE_BYTES } from './format'
import { capture } from './microphone'

afterEach(() => vi.unstubAllGlobals())

test('rapid stop, restart and navigation only release the intended session once', () => {
  vi.stubGlobal('AudioContext', class { close = vi.fn() })
  const make = () => {
    const session = new RecorderSession()
    const mic = { stop: vi.fn(), dispose: vi.fn() }
    const close = vi.fn()
    session.mic = mic
    session.socket = { close, pause: vi.fn(), stop: vi.fn(), audio: vi.fn() }
    return { session, mic, close }
  }
  const first = make()
  first.session.stop()
  first.session.stop()
  first.session.release(true)
  const next = make()
  first.session.dispose()
  first.session.dispose()
  expect(first.mic.stop).toHaveBeenCalledOnce()
  expect(first.mic.dispose).toHaveBeenCalledExactlyOnceWith(true)
  expect(first.close).toHaveBeenCalledOnce()
  expect(first.session.ctx.close).toHaveBeenCalledOnce()
  expect(next.mic.dispose).not.toHaveBeenCalled()
  next.session.dispose()
  expect(next.mic.dispose).toHaveBeenCalledExactlyOnceWith(false)
  expect(next.close).toHaveBeenCalledOnce()
})

test('a late permission grant releases tracks after the context closes', async () => {
  const stop = vi.fn()
  const ctx = { state: 'running', audioWorklet: { addModule: vi.fn() } }
  const mediaDevices = { getUserMedia: async () => {
    ctx.state = 'closed'
    return { getTracks: () => [{ stop }] }
  } }
  vi.stubGlobal('navigator', { mediaDevices })
  const events = { finish: vi.fn(), failed: vi.fn(), audio: vi.fn() }
  expect(await capture(ctx as unknown as AudioContext, events)).toBeUndefined()
  expect(stop).toHaveBeenCalledOnce()
  expect(events.audio).not.toHaveBeenCalled()
})

test('stop while waiting for permission disposes a late microphone and skips connection', async () => {
  vi.stubGlobal('AudioContext', class { resume = vi.fn(); close = vi.fn() })
  const session = new RecorderSession()
  const connect = vi.fn()
  const mic = { dispose: vi.fn(), stop: vi.fn() }
  const pending = session.initialize(connect, async () => {
    session.stop()
    return mic
  })
  await pending
  expect(mic.dispose).toHaveBeenCalledExactlyOnceWith(false)
  expect(connect).not.toHaveBeenCalled()
  expect(session.ctx.close).toHaveBeenCalledOnce()
})

test('stop during context resume skips capture and connection', async () => {
  vi.stubGlobal('AudioContext', class { resume = vi.fn(); close = vi.fn() })
  const session = new RecorderSession()
  const connect = vi.fn(), startMic = vi.fn()
  const pending = session.initialize(connect, startMic)
  session.stop()
  await pending
  expect(connect).not.toHaveBeenCalled()
  expect(startMic).not.toHaveBeenCalled()
})

test('immediate PCM is delivered once in order, including the final flush after Stop', async () => {
  vi.stubGlobal('AudioContext', class { resume = vi.fn(); close = vi.fn() })
  const session = new RecorderSession()
  const socket = { audio: vi.fn(), close: vi.fn(), pause: vi.fn(), stop: vi.fn() }
  const frames = [new ArrayBuffer(4), new ArrayBuffer(6), new ArrayBuffer(2)]
  await session.initialize(() => socket, async () => {
    session.audio(frames[0])
    return { dispose: vi.fn(), stop: vi.fn() }
  })
  session.audio(frames[1])
  session.stop()
  session.audio(frames[2])
  session.dispose()
  expect(socket.audio.mock.calls).toEqual(frames.map(frame => [frame]))
})

test('pre-socket overflow closes capture and disposes a late microphone without connecting', async () => {
  vi.stubGlobal('AudioContext', class { resume = vi.fn(); close = vi.fn() })
  const session = new RecorderSession()
  const connect = vi.fn()
  const mic = { stop: vi.fn(), dispose: vi.fn() }
  await session.initialize(connect, async () => {
    for (let i = 0; i < MAX_EARLY_CHUNKS; i++)
      expect(session.audio(new ArrayBuffer(CHUNK * SAMPLE_BYTES))).toBe(true)
    expect(session.audio(new ArrayBuffer(2))).toBe(false)
    return mic
  })
  expect(session.ctx.close).toHaveBeenCalledOnce()
  expect(mic.dispose).toHaveBeenCalledExactlyOnceWith(false)
  expect(connect).not.toHaveBeenCalled()
})

test('a single oversized pre-socket chunk cannot bypass the memory bound', () => {
  vi.stubGlobal('AudioContext', class { close = vi.fn() })
  const session = new RecorderSession()
  expect(session.audio(new ArrayBuffer(CHUNK * SAMPLE_BYTES + 2))).toBe(false)
  expect(session.ctx.close).toHaveBeenCalledOnce()
})
