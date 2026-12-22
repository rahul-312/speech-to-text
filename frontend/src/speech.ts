import languages from '../../speech_engine/languages.json'

const scripts = Object.entries(languages).map(([code, spec]) => ({
  code, name: spec.name, start: parseInt(spec.start, 16), end: parseInt(spec.end, 16),
}))
const english = scripts.find((s) => s.code === 'en')!

function splitByScript(text: string) {
  const parts: { script: typeof english; text: string }[] = []
  let current: typeof english | undefined
  let buffer = ''
  for (const char of text) {
    if (/\p{L}/u.test(char)) {
      const point = char.codePointAt(0)!
      const script = scripts.find((s) => point >= s.start && point <= s.end) ?? english
      if (current && current !== script) {
        parts.push({ script: current, text: buffer })
        buffer = ''
      }
      current = script
    }
    buffer += char
  }
  if (buffer.trim()) parts.push({ script: current ?? english, text: buffer })
  return parts
}

/** Chrome fills the voice list asynchronously, so wait briefly for it. */
function loadVoices(): Promise<SpeechSynthesisVoice[]> {
  const now = speechSynthesis.getVoices()
  if (now.length) return Promise.resolve(now)
  return new Promise((resolve) => {
    const finish = () => resolve(speechSynthesis.getVoices())
    speechSynthesis.addEventListener('voiceschanged', finish, { once: true })
    setTimeout(finish, 1000)
  })
}

/** Speak each text in turn. Returns a warning to show, or null. */
export async function speak(texts: string[], onEnd: () => void): Promise<string | null> {
  if (!('speechSynthesis' in window)) {
    onEnd()
    return 'This browser cannot read text aloud.'
  }
  speechSynthesis.cancel()
  const voices = await loadVoices()
  const parts = texts.flatMap(splitByScript)
  if (!parts.length) { onEnd(); return null }
  const missing = new Set<string>()
  parts.forEach(({ script, text }, i) => {
    const utterance = new SpeechSynthesisUtterance(text)
    utterance.lang = script.code + '-IN'
    const voice = voices.find((v) => v.lang.replace('_', '-').toLowerCase() === utterance.lang.toLowerCase())
      ?? voices.find((v) => v.lang.toLowerCase().split(/[-_]/)[0] === script.code)
    if (voice) utterance.voice = voice
    else missing.add(script.name)
    if (i === parts.length - 1) {
      utterance.onerror = onEnd
      utterance.onend = onEnd
    }
    speechSynthesis.speak(utterance)
  })
  return missing.size
    ? 'No voice found for ' + [...missing].join(', ') + '. Some words may be skipped or mispronounced.'
    : null
}

export const stopSpeaking = () => window.speechSynthesis?.cancel()
