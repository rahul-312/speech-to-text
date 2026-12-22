import format from '../../../speech_engine/format.json'

export const { sampleRate: RATE, chunkMs: CHUNK_MS, melBins: BINS } = format
export const CHUNK = RATE * CHUNK_MS / 1000
export const SAMPLE_BYTES = Int16Array.BYTES_PER_ELEMENT
export const MAX_EARLY_CHUNKS = 15000 / CHUNK_MS
export const MAX_SECONDS = 9 * 60
export const samplesToMs = (samples: number) => samples * 1000 / RATE
