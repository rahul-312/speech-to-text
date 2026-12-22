// @vitest-environment jsdom
import { act, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, test, vi } from 'vitest'
import Record from './Record'

test('Cancel during permission prompt discards a late stream and keeps the page idle', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  let grant!: (stream: MediaStream) => void
  const permission = new Promise<MediaStream>(resolve => { grant = resolve })
  const getUserMedia = vi.fn(() => permission)
  const socket = vi.fn()
  const worklet = vi.fn()
  const close = vi.fn()
  vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })
  vi.stubGlobal('WebSocket', socket)
  vi.stubGlobal('AudioWorkletNode', worklet)
  vi.stubGlobal('AudioContext', class {
    state = 'running'
    audioWorklet = { addModule: vi.fn() }
    async resume() {}
    async close() { this.state = 'closed'; close() }
  })
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const button = (label: string) => Array.from(host.querySelectorAll('button'))
    .find(element => element.textContent?.trim() === label)
  try {
    await act(async () => root.render(<StrictMode><Record /></StrictMode>))
    await act(async () => button('Start recording')!.click())
    expect(getUserMedia).toHaveBeenCalledOnce()
    await act(async () => button('Cancel')!.click())
    expect(close).toHaveBeenCalledOnce()
    const stop = vi.fn()
    await act(async () => {
      grant({ getTracks: () => [{ stop }] } as unknown as MediaStream)
      await permission
    })
    expect(stop).toHaveBeenCalledOnce()
    expect(worklet).not.toHaveBeenCalled()
    expect(socket).not.toHaveBeenCalled()
    expect(host.querySelector('[role=status]')?.textContent).toBe('Ready to record')
    expect(button('Start recording')?.disabled).toBe(false)
    expect(button('Cancel')).toBeUndefined()
    expect(button('Stop')).toBeUndefined()
    expect(host.querySelector('audio, [role=alert]')).toBeNull()
  } finally {
    await act(async () => root.unmount())
    host.remove()
    vi.unstubAllGlobals()
  }
})

test.each(['early processor error', 'socket constructor error'])(
  '%s releases all capture resources and allows retry',
  async failure => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    const track = Object.assign(new EventTarget(), { stop: vi.fn() })
    const tracks = () => [track]
    const getUserMedia = async () => ({ getTracks: tracks, getAudioTracks: tracks })
    vi.stubGlobal('navigator', { mediaDevices: { getUserMedia } })

    const close = vi.fn()
    const disconnect = vi.fn()
    const port = { onmessage: null }
    const socket = vi.fn()
    vi.stubGlobal('WebSocket', class {
      constructor() {
        socket()
        throw new Error('Socket creation failed')
      }
    })
    vi.stubGlobal('AudioContext', class {
      audioWorklet = { addModule: vi.fn() }
      resume = vi.fn()
      close = close
      createBiquadFilter() { return { frequency: {}, Q: {}, connect: vi.fn() } }
      createMediaStreamSource() { return { connect: (filter: unknown) => filter } }
    })
    vi.stubGlobal('AudioWorkletNode', class extends EventTarget {
      port = port
      connect() {
        // Fire after capture registers its listeners but before initialize
        // resumes with the newly created microphone handle.
        if (failure === 'early processor error')
          queueMicrotask(() => this.dispatchEvent(new Event('processorerror')))
      }
      disconnect = disconnect
    })

    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    const start = () => Array.from(host.querySelectorAll('button'))
      .find(button => button.textContent?.trim() === 'Start recording')
    try {
      await act(async () => root.render(<StrictMode><Record /></StrictMode>))
      await act(async () => start()!.click())
      expect(socket).toHaveBeenCalledTimes(failure === 'early processor error' ? 0 : 1)
      expect(track.stop).toHaveBeenCalledOnce()
      expect(disconnect).toHaveBeenCalledOnce()
      expect(port.onmessage).toBeNull()
      expect(close).toHaveBeenCalledOnce()
      expect(host.querySelector('[role=alert]')?.textContent).toBe(
        failure === 'early processor error' ? 'Audio processing stopped unexpectedly.' : 'Could not start the microphone.',
      )
      expect(host.querySelector('[role=status]')?.textContent).toBe('Ready to record')
      expect(start()?.disabled).toBe(false)
      expect(host.querySelector('audio')).toBeNull()
    } finally {
      await act(async () => root.unmount())
      host.remove()
      vi.unstubAllGlobals()
    }
    expect(track.stop).toHaveBeenCalledOnce()
    expect(disconnect).toHaveBeenCalledOnce()
    expect(close).toHaveBeenCalledOnce()
  },
)
