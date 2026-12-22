import { MAX_SECONDS } from './audio/format'

export type Phase = 'idle' | 'connecting' | 'recording' | 'stopping' | 'done'
export type Features = { type: 'features'; samples: number; frames: number; compute_ms: number; bands: number[] }
export interface RecorderState {
  features: Features | null
  phase: Phase
  id: string | null
  maxMs: number
  finals: { id: number; text: string }[]
  interim: string
  limited: boolean
  interrupted: boolean
  error: string | null
}
export type ServerEvent =
  | Features
  | { type: 'ready'; id: string | null; max_ms: number }
  | { type: 'interim'; text: string }
  | { type: 'final'; segment: { id: number; seq: number; text: string } }
  | { type: 'limit' }
  | { type: 'error'; message: string; code?: string }
  | { type: 'done'; id: string | null; status: string; samples?: number }
export type Action =
  | ServerEvent
  | { type: 'connect' }
  | { type: 'reset' }
  | { type: 'stopping' }
  | { type: 'closed' }

export const initial: RecorderState = {
  features: null,
  phase: 'idle', id: null, maxMs: MAX_SECONDS * 1000, finals: [], interim: '',
  limited: false, interrupted: false, error: null,
}

export function reducer(s: RecorderState, a: Action): RecorderState {
  switch (a.type) {
    case 'reset': return initial
    case 'connect': return { ...initial, phase: 'connecting' }
    case 'features': return { ...s, features: a }
    case 'ready': return { ...s, phase: 'recording', id: a.id, maxMs: a.max_ms }
    case 'interim': return { ...s, interim: a.text }
    case 'final': return { ...s, interim: '', finals: [...s.finals, a.segment] }
    case 'stopping': return s.phase === 'recording' ? { ...s, phase: 'stopping' } : s
    case 'limit': return { ...s, limited: true, phase: 'stopping' }
    case 'error': return { ...s, error: a.message }
    case 'done': return { ...s, phase: 'done', interim: '', interrupted: Boolean(s.error) || a.status !== 'completed' }
    case 'closed':
      if (s.phase === 'done') return s
      return {
        ...s,
        phase: s.phase === 'connecting' ? 'idle' : 'done',
        interrupted: s.phase !== 'connecting',
        error: s.error ?? 'Connection lost.',
      }
  }
}
