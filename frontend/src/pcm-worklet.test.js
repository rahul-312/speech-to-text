import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'
import { RATE, CHUNK } from './audio/format'
import { expect, test } from 'vitest'

test('quiet audio stays quiet around loud speech and Stop preserves the tail', () => {
  const messages = []
  let mic
  runInNewContext(readFileSync('public/pcm-worklet.js', 'utf8'), {
    sampleRate: 48000,
    AudioWorkletProcessor: class {
      port = { postMessage: message => messages.push(message) }
    },
    registerProcessor: (_, Worklet) => { mic = new Worklet({ processorOptions: { rate: RATE, chunk: CHUNK } }) },
  })
  for (const level of [0.005, 0.005, 0.2, 0.005, 0]) {
    mic.process([[new Float32Array(4800).fill(level)]])
    const samples = new Int16Array(messages.at(-1).pcm)
    expect(samples.length).toBe(1600)
    expect(Math.max(...samples) / 32767).toBeCloseTo(level, 4)
  }
  mic.process([[new Float32Array(90).fill(-0.25)]])
  mic.port.onmessage()
  expect(new Int16Array(messages.at(-2).pcm)).toEqual(new Int16Array(30).fill(-8192))
  expect(messages.at(-1)).toBe('flushed')
})
