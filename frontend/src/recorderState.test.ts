import { expect, test } from 'vitest'
import { initial, reducer } from './recorderState'
import type { Action } from './recorderState'

const run = (...actions: Action[]) => actions.reduce(reducer, initial)
const ready: Action = { type: 'ready', id: 'a', max_ms: 1000 }

test('preview keeps the flushed counts until the next test without a history id', () => {
  const s = run({ type: 'connect' }, { type: 'ready', id: null, max_ms: 1000 },
    { type: 'stopping' }, { type: 'features', samples: 1600, frames: 9, compute_ms: 1, bands: [] },
    { type: 'done', id: null, status: 'completed' }, { type: 'closed' })
  expect(s.features?.frames).toBe(9)
  expect(s.error).toBeNull()
  expect(reducer(s, { type: 'connect' }).features).toBeNull()
})

const final = (id: number, text: string): Action => ({ type: 'final', segment: { id, seq: id, text } })

test('interims replace each other and a final clears them', () => {
  const s = run({ type: 'connect' }, ready, { type: 'interim', text: 'मैं' },
    { type: 'interim', text: 'मैं office' })
  expect(s.interim).toBe('मैं office')
  const t = reducer(s, final(1, 'मैं office जा रहा हूँ'))
  expect(t.interim).toBe('')
  expect(t.finals.map((f) => f.text)).toEqual(['मैं office जा रहा हूँ'])
})

test('losing the socket keeps text and reports it', () => {
  const s = run({ type: 'connect' }, ready, final(1, 'hi'), { type: 'closed' })
  expect(s.phase).toBe('done')
  expect(s.interrupted).toBe(true)
  expect(s.finals).toHaveLength(1)
  expect(s.error).toMatch(/Connection lost/)
})

test('close after done is not an error, and a new recording resets', () => {
  const s = run({ type: 'connect' }, ready, { type: 'limit' },
    { type: 'done', id: 'a', status: 'completed' }, { type: 'closed' })
  expect(s.error).toBeNull()
  expect(s.limited).toBe(true)
  expect(reducer(s, { type: 'connect' }).limited).toBe(false)
})

test('the polished text replaces the live text', () => {
  const s = run({ type: 'connect' }, ready, final(1, 'live'), { type: 'polishing' },
    { type: 'polished', segments: [{ id: 9, text: 'polished' }] },
    { type: 'done', id: 'a', status: 'completed' })
  expect(s.finals.map((f) => f.text)).toEqual(['polished'])
  expect(s.polishing).toBe(false)
})
