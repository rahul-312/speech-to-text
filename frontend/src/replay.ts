import { RATE, CHUNK, MAX_SECONDS, samplesToMs } from './audio/format'

// Inspect a bounded prefix before allocating the whole file or a decoded buffer.
async function checkWav(file: File) {
  const header = new DataView(await file.slice(0, 1024 * 1024).arrayBuffer())
  if (header.byteLength < 12 || header.getUint32(0) !== 0x52494646 || header.getUint32(8) !== 0x57415645)
    throw new Error('Choose a WAV file.')
  const end = header.getUint32(4, true) + 8
  if (end > file.size) throw new Error('Truncated WAV file.')
  let bytesPerSecond = 0
  for (let pos = 12; pos + 8 <= Math.min(header.byteLength, end);) {
    const tag = header.getUint32(pos)
    const size = header.getUint32(pos + 4, true)
    const body = pos + 8
    if (body + size > end) throw new Error('Truncated WAV chunk.')
    if (tag === 0x666d7420) { // fmt
      if (bytesPerSecond || size < 16 || body + size > header.byteLength) break
      let encoding = header.getUint16(body, true)
      if (encoding === 0xfffe && size >= 40) encoding = header.getUint32(body + 24, true)
      const channels = header.getUint16(body + 2, true)
      const rate = header.getUint32(body + 4, true)
      const align = header.getUint16(body + 12, true)
      const bits = header.getUint16(body + 14, true)
      if (channels < 1 || channels > 2) throw new Error('Choose a mono or stereo WAV.')
      if (!(encoding === 1 && [8, 16, 24, 32].includes(bits)) && !(encoding === 3 && [32, 64].includes(bits)))
        throw new Error('Choose an uncompressed PCM or float WAV.')
      if (!rate || align !== channels * bits / 8 || rate * align !== header.getUint32(body + 8, true)) break
      bytesPerSecond = rate * align
    }
    if (tag === 0x64617461 && bytesPerSecond && size) { // data
      if (size > bytesPerSecond * MAX_SECONDS) throw new Error('WAV exceeds the recording limit.')
      return
    }
    pos = body + size + (size % 2)
  }
  throw new Error('Invalid WAV or metadata exceeds 1 MiB.')
}

export async function decodeWav(file: File) {
  if (file.size > 100 * 1024 * 1024) throw new Error('Choose a WAV under 100 MiB.')
  await checkWav(file)
  const bytes = await file.arrayBuffer()
  const context = new OfflineAudioContext(1, 1, RATE)
  const decoded = await context.decodeAudioData(bytes)
  if (!decoded.length || decoded.duration > MAX_SECONDS) throw new Error(`Choose a non-empty WAV up to ${MAX_SECONDS / 60} minutes long.`)
  if (decoded.numberOfChannels === 1) return decoded
  const mono = context.createBuffer(1, decoded.length, RATE)
  const output = mono.getChannelData(0)
  for (let c = 0; c < decoded.numberOfChannels; c++) {
    const input = decoded.getChannelData(c)
    for (let i = 0; i < output.length; i++) output[i] += input[i] / decoded.numberOfChannels
  }
  return mono
}

// Follow the audio clock so a late timer never skips a chunk or sends future audio.
export function chunkSender(samples: Float32Array, send: (pcm: ArrayBuffer) => void) {
  let offset = 0
  return (seconds: number, flush = false) => {
    const end = Math.min(samples.length, Math.max(0, Math.floor(seconds * RATE)))
    while (offset + CHUNK <= end || (flush && offset < end)) {
      const count = Math.min(CHUNK, end - offset)
      const pcm = new Int16Array(count)
      for (let i = 0; i < count; i++) {
        pcm[i] = Math.max(-32768, Math.min(32767, Math.round(samples[offset + i] * 32768)))
      }
      send(pcm.buffer)
      offset += count
    }
    return samplesToMs(end)
  }
}

interface ReplayEvents {
  audio: (pcm: ArrayBuffer) => void
  progress: (ms: number) => void
  pause: () => void
  finish: () => void
}

export function playReplay(ctx: AudioContext, buffer: AudioBuffer, events: ReplayEvents) {
  const source = ctx.createBufferSource()
  source.buffer = buffer
  source.connect(ctx.destination)
  const advance = chunkSender(buffer.getChannelData(0), events.audio)
  const start = ctx.currentTime
  let finished = false
  const tick = () => {
    if (!finished) events.progress(advance(ctx.currentTime - start))
  }
  const timer = window.setInterval(tick, 50)
  function dispose() {
    finished = true
    clearInterval(timer)
    source.onended = null
    source.disconnect()
  }
  function finish(seconds: number) {
    if (finished) return
    dispose()
    events.progress(advance(seconds, true))
    events.finish()
  }
  source.onended = () => finish(Infinity)
  source.start(start)
  return {
    dispose,
    stop: () => finish(ctx.currentTime - start),
    pause: async () => {
      await ctx.suspend()
      if (finished) return
      tick()
      events.pause()
    },
    resume: () => ctx.resume(),
  }
}
