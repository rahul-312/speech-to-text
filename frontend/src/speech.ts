import languages from '../../speech_engine/languages.json'

const scripts = Object.entries(languages).map(([code, spec]) => ({
  code, name: spec.name, start: parseInt(spec.start, 16), end: parseInt(spec.end, 16),
}))
const english = scripts.find((s) => s.code === 'en')!

export function splitByScript(text: string) {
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

export function selectVoice(voices: SpeechSynthesisVoice[], code: string) {
  return voices.find(v => v.lang.replace('_', '-').toLowerCase() === code + '-in')
    ?? voices.find(v => v.lang.toLowerCase().split(/[-_]/)[0] === code)
}

/** Chrome fills the voice list asynchronously, so wait briefly for it. */
function loadVoices(): Promise<SpeechSynthesisVoice[]> {
  const now = speechSynthesis.getVoices()
  if (now.length) return Promise.resolve(now)
  return new Promise((resolve) => {
    const finish = () => {
      clearTimeout(timer)
      speechSynthesis.removeEventListener('voiceschanged', finish)
      resolve(speechSynthesis.getVoices())
    }
    const timer = setTimeout(finish, 1000)
    speechSynthesis.addEventListener('voiceschanged', finish, { once: true })
  })
}

let generation = 0

/** Speak each text in turn. Returns a warning to show, or null. */
export async function speak(texts: string[], onEnd: () => void): Promise<string | null> {
  if (!('speechSynthesis' in window)) {
    onEnd()
    return 'This browser cannot read text aloud.'
  }
  const current = ++generation
  speechSynthesis.cancel()
  const voices = await loadVoices()
  if (current !== generation) return null
  const parts = texts.flatMap(splitByScript)
  if (!parts.length) { onEnd(); return null }
  const missing = new Set<string>()
  parts.forEach(({ script, text }, i) => {
    const utterance = new SpeechSynthesisUtterance(text)
    utterance.lang = script.code + '-IN'
    const voice = selectVoice(voices, script.code)
    if (voice) utterance.voice = voice
    else missing.add(script.name)
    if (i === parts.length - 1) {
      utterance.onerror = utterance.onend = () => {
        if (current === generation) onEnd()
      }
    }
    speechSynthesis.speak(utterance)
  })
  return missing.size
    ? 'No voice found for ' + [...missing].join(', ') + '. Some words may be skipped or mispronounced.'
    : null
}

export function stopSpeaking() {
  generation++
  window.speechSynthesis?.cancel()
}
