const RATE = 16000
const CHUNK = 1600

export async function decodeWav(file: File) {
  if (file.size > 100 * 1024 * 1024) throw new Error('Choose a WAV under 100 MiB.')
  const bytes = await file.arrayBuffer()
  const header = new TextDecoder().decode(bytes.slice(0, 12))
  if (!header.startsWith('RIFF') || !header.endsWith('WAVE')) throw new Error('Choose a WAV file.')
  const context = new OfflineAudioContext(1, 1, RATE)
  const decoded = await context.decodeAudioData(bytes)
  if (!decoded.length || decoded.duration > 540) throw new Error('Choose a non-empty WAV up to 9 minutes long.')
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
    return end / 16
  }
}

export function playReplay(ctx: AudioContext, buffer: AudioBuffer, ws: WebSocket,
  progress: (ms: number) => void, stopping: () => void) {
  const source = ctx.createBufferSource()
  source.buffer = buffer
  source.connect(ctx.destination)
  const advance = chunkSender(buffer.getChannelData(0), pcm => ws.send(pcm))
  const start = ctx.currentTime
  let finished = false
  const tick = () => {
    if (ws.readyState === WebSocket.OPEN) progress(advance(ctx.currentTime - start))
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
    stopping()
    if (ws.readyState === WebSocket.OPEN) {
      progress(advance(seconds, true))
      ws.send(JSON.stringify({ type: 'stop' }))
    }
  }
  source.onended = () => finish(Infinity)
  source.start(start)
  return {
    dispose,
    stop: () => finish(ctx.currentTime - start),
    pause: async () => {
      await ctx.suspend()
      if (finished || ws.readyState !== WebSocket.OPEN) return
      tick()
      ws.send(JSON.stringify({ type: 'pause' }))
    },
    resume: () => ctx.resume(),
  }
}
