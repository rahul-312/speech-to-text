import { RATE, SAMPLE_BYTES } from './audio/format'

// Wrap the worklet's mono PCM16LE in a WAV header for the browser player.
export function recordingWav(chunks: ArrayBuffer[]) {
  const size = chunks.reduce((total, chunk) => total + chunk.byteLength, 0)
  const header = new DataView(new ArrayBuffer(44))
  header.setUint32(0, 0x52494646) // RIFF
  header.setUint32(4, 36 + size, true)
  header.setUint32(8, 0x57415645) // WAVE
  header.setUint32(12, 0x666d7420) // fmt
  header.setUint32(16, 16, true)
  header.setUint16(20, 1, true) // linear PCM
  header.setUint16(22, 1, true)
  header.setUint32(24, RATE, true)
  header.setUint32(28, RATE * SAMPLE_BYTES, true)
  header.setUint16(32, SAMPLE_BYTES, true)
  header.setUint16(34, SAMPLE_BYTES * 8, true)
  header.setUint32(36, 0x64617461) // data
  header.setUint32(40, size, true)
  return new Blob([header, ...chunks], { type: 'audio/wav' })
}
