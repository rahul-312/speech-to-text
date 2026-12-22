import { afterEach, expect, test, vi } from 'vitest'
import { RecorderSession } from './recorderSession'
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
