import { useEffect, useState } from 'react'
import { MAX_SECONDS } from '../audio/format'
import { decodeWav } from '../replay'

interface Props {
  busy: boolean
  elapsed: number
  onSelect: () => void
  onDecoded: (audio: AudioBuffer) => void
  buffer?: AudioBuffer
}

export function WavInput({ busy, elapsed, onSelect, onDecoded, buffer }: Props) {
  const [file, setFile] = useState<File>()
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')

  useEffect(() => {
    if (!file) return
    const src = URL.createObjectURL(file)
    let cancelled = false
    decodeWav(file).then(audio => {
      if (!cancelled) {
        setUrl(src)
        onDecoded(audio)
      }
    }).catch(err => {
      if (!cancelled) setError(err instanceof DOMException ? 'Unable to decode this WAV.' : err.message)
    })
    return () => {
      cancelled = true
      URL.revokeObjectURL(src)
    }
  }, [file, onDecoded])

  function selectFile(next?: File) {
    onSelect()
    setFile(next)
    setUrl('')
    setError('')
  }
  return (
    <div className="mb-5 space-y-3">
      <input aria-label="Choose WAV file" type="file" accept=".wav,audio/wav,audio/x-wav"
        className="w-full text-sm file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-line file:px-4 file:py-2 file:font-semibold"
        disabled={busy} onChange={e => selectFile(e.target.files?.[0])} />
      {error && <p role="alert" className="text-sm text-danger">{error}</p>}
      {buffer && !busy && (
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-sm text-muted">Play locally</span>
          <audio className="h-10 min-w-0 flex-1 basis-52" aria-label="Play locally" controls src={url} />
        </div>
      )}
      {buffer && <progress aria-label="Replay progress" className="block h-2 w-full accent-accent"
        value={elapsed} max={buffer.duration * 1000} />}
      <p className="text-xs text-muted">Up to 100 MiB. The {MAX_SECONDS / 60}-minute session limit includes pauses.</p>
    </div>
  )
}
