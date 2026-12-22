import { afterEach, expect, test, vi } from 'vitest'
import { speak } from './speech'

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
