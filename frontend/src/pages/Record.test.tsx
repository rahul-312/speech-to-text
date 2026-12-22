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
