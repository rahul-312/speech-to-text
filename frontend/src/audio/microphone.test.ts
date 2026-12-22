import { afterEach, expect, test, vi } from 'vitest'
import { capture } from './microphone'

afterEach(() => vi.unstubAllGlobals())

test.each(['ended', 'processorerror'])('reports %s and releases device listeners', async kind => {
  const track = Object.assign(new EventTarget(), { stop: vi.fn() })
  const stream = { getTracks: () => [track], getAudioTracks: () => [track] }
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia: async () => stream } })
  const node = Object.assign(new EventTarget(), { port: {}, connect: vi.fn(), disconnect: vi.fn() })
  vi.stubGlobal('AudioWorkletNode', class { constructor() { return node } })
  const filter = { frequency: {}, Q: {}, connect: vi.fn() }
  const ctx = {
    audioWorklet: { addModule: vi.fn() },
    createBiquadFilter: () => filter,
    createMediaStreamSource: () => ({ connect: () => filter }),
  } as unknown as AudioContext
  const failed = vi.fn()
  const mic = await capture(ctx, { audio: vi.fn(), finish: vi.fn(), failed })
  const target = kind === 'ended' ? track : node
  target.dispatchEvent(new Event(kind))
  expect(failed).toHaveBeenCalledOnce()
  mic?.dispose(false)
  target.dispatchEvent(new Event(kind))
  expect(failed).toHaveBeenCalledOnce()
  expect(track.stop).toHaveBeenCalledOnce()
  expect(node.disconnect).toHaveBeenCalledOnce()
})
