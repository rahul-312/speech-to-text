import { recordingWav } from './recording'
import { expect, test, vi } from 'vitest'
import { chunkSender, decodeWav } from './replay'

test('late ticks catch up, paused ticks do not duplicate audio and EOF flushes once', () => {
  const samples = Float32Array.from({ length: 4807 }, (_, i) => (i - 2400) / 32768)
  const chunks: Int16Array[] = []
  const advance = chunkSender(samples, data => chunks.push(new Int16Array(data)))
  advance(0.09)
  expect(chunks).toHaveLength(0)
  advance(0.22)
  advance(0.22)
  expect(chunks).toHaveLength(2)
  advance(Infinity, true)
  advance(Infinity, true)
  expect(chunks.map(c => c.length)).toEqual([1600, 1600, 1600, 7])
  expect(chunks.flatMap(c => Array.from(c))).toEqual(Array.from(samples, x => x * 32768))
})

test('early Stop includes only played samples and clips PCM safely', () => {
  const samples = new Float32Array(16000)
  samples.set([-2, -1, 0, 0.5, 1, 2])
  const chunks: Int16Array[] = []
  const advance = chunkSender(samples, data => chunks.push(new Int16Array(data)))
  expect(advance(0.125, true)).toBe(125)
  expect(chunks.map(c => c.length)).toEqual([1600, 400])
  expect(Array.from(chunks[0].slice(0, 6))).toEqual([-32768, -32768, 0, 16384, 32767, 32767])
})

test('rejects non-WAV input before opening a decoder', async () => {
  await expect(decodeWav(new File(['wrong'], 'wrong.wav'))).rejects.toThrow('Choose a WAV file')
})

test('rejects oversized, truncated, multichannel and long WAVs before full reads', async () => {
  const bytes = await recordingWav([new ArrayBuffer(3200)]).arrayBuffer()
  const header = new DataView(bytes)
  const check = async (expected: RegExp) => {
    const file = new File([bytes], 'clip.wav')
    const read = vi.spyOn(file, 'arrayBuffer')
    await expect(decodeWav(file)).rejects.toThrow(expected)
    expect(read).not.toHaveBeenCalled()
  }
  await expect(decodeWav({ size: 101 * 1024 ** 2 } as File)).rejects.toThrow(/100 MiB/)
  header.setUint16(22, 8, true)
  await check(/mono or stereo/)
  header.setUint16(22, 1, true)
  header.setUint32(24, 1, true)
  header.setUint32(28, 2, true)
  await check(/limit/)
  header.setUint32(40, 6400, true)
  await check(/Truncated/)
})

test('accepts a valid recorded PCM header', async () => {
  const file = new File([recordingWav([new ArrayBuffer(3200)])], 'clip.wav')
  const result = { numberOfChannels: 1, duration: 0.1, length: 1600 }
  vi.stubGlobal('OfflineAudioContext', class { decodeAudioData = async () => result })
  try {
    expect(await decodeWav(file)).toBe(result)
  } finally {
    vi.unstubAllGlobals()
  }
})
