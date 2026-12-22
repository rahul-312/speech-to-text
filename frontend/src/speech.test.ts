import { afterEach, expect, test, vi } from 'vitest'
import { selectVoice, speak, splitByScript, stopSpeaking } from './speech'

afterEach(() => { vi.unstubAllGlobals() })

test('read aloud changes voices within a sentence and reports unavailable voices', async () => {
  const queued: SpeechSynthesisUtterance[] = []
  const speechSynthesis = {
    cancel: vi.fn(),
    getVoices: () => ['en-US', 'kn_IN', 'en-IN'].map((lang) => ({ lang })),
    speak: (part: SpeechSynthesisUtterance) => queued.push(part),
  }
  vi.stubGlobal('speechSynthesis', speechSynthesis)
  vi.stubGlobal('window', { speechSynthesis })
  vi.stubGlobal('SpeechSynthesisUtterance', class {
    text: string
    constructor(text: string) { this.text = text }
  })
  const end = vi.fn()
  const sentence = 'ನಾಳೆ meeting ಇದೆ. తెలుగు మాట్లాడండి!'
  const warning = await speak([sentence], end)
  expect(queued.map((part) => part.text).join('')).toBe(sentence)
  expect(queued.map((part) => part.lang)).toEqual(['kn-IN', 'en-IN', 'kn-IN', 'te-IN'])
  expect(queued[0].voice?.lang).toBe('kn_IN')
  expect(queued[1].voice?.lang).toBe('en-IN')
  expect(warning).toContain('Telugu')
  expect(warning).not.toContain('Kannada')
  expect(end).not.toHaveBeenCalled()
  queued[3].onend?.(new Event('end') as SpeechSynthesisEvent)
  expect(end).toHaveBeenCalledOnce()
})

test('stop cancels pending voice loading and timeout removes the listener', async () => {
  vi.useFakeTimers()
  try {
    const speechSynthesis = {
      cancel: vi.fn(), getVoices: () => [], speak: vi.fn(),
      addEventListener: vi.fn(), removeEventListener: vi.fn(),
    }
    vi.stubGlobal('speechSynthesis', speechSynthesis)
    vi.stubGlobal('window', { speechSynthesis })
    const pending = speak(['private text'], vi.fn())
    stopSpeaking()
    vi.advanceTimersByTime(1000)
    await pending
    expect(speechSynthesis.removeEventListener).toHaveBeenCalledOnce()
    expect(speechSynthesis.speak).not.toHaveBeenCalled()
  } finally {
    vi.useRealTimers()
  }
})

test('script boundaries and preferred regional voices', () => {
  expect(splitByScript('\u0915\u093e\u092e office').map(p => p.script.code)).toEqual(['hi', 'en'])
  const voices = [{ lang: 'en-US' }, { lang: 'en_IN' }] as SpeechSynthesisVoice[]
  expect(selectVoice(voices, 'en')).toBe(voices[1])
})

test('old completion cannot interrupt restarted playback', async () => {
  const queue: SpeechSynthesisUtterance[] = []
  const synth = { cancel: vi.fn(), getVoices: () => [{ lang: 'en-IN' }], speak: (u: SpeechSynthesisUtterance) => queue.push(u) }
  vi.stubGlobal('window', { speechSynthesis: synth })
  vi.stubGlobal('speechSynthesis', synth)
  vi.stubGlobal('SpeechSynthesisUtterance', class {})
  const old = vi.fn(), current = vi.fn()
  await speak(['old'], old)
  stopSpeaking()
  await speak(['new'], current)
  queue[0].onend?.(new Event('end') as SpeechSynthesisEvent)
  expect(old).not.toHaveBeenCalled()
  expect(current).not.toHaveBeenCalled()
  queue[1].onend?.(new Event('end') as SpeechSynthesisEvent)
  expect(current).toHaveBeenCalledOnce()
})
