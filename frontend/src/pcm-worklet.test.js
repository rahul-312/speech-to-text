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

test.each([44100, 48000, 16000])('one second at %i Hz produces exactly 16000 samples', sampleRate => {
  const messages = []
  let mic
  runInNewContext(readFileSync('public/pcm-worklet.js', 'utf8'), {
    sampleRate,
    AudioWorkletProcessor: class {
      port = { postMessage: message => messages.push(message) }
    },
    registerProcessor: (_, Worklet) => { mic = new Worklet({ processorOptions: { rate: RATE, chunk: CHUNK } }) },
  })
  const input = new Float32Array(sampleRate).fill(-0.25)
  for (let i = 0; i < input.length; i += 128) mic.process([[input.subarray(i, i + 128)]])
  mic.port.onmessage()
  expect(mic.process([[input]])).toBe(false)
  mic.port.onmessage()
  expect(messages.pop()).toBe('flushed')
  expect(messages).toHaveLength(10)
  for (const { pcm } of messages) {
    const samples = new Int16Array(pcm)
    expect(samples.length).toBe(CHUNK)
    expect(samples.every(value => value === -8192)).toBe(true)
  }
})
