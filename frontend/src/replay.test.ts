import { expect, test } from 'vitest'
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
