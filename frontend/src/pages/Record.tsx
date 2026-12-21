import { useEffect, useState } from 'react'
import { decodeWav } from '../replay'
import { clock } from '../api'
import { Mic, Square, Wave } from '../icons'
import { useRecorder } from '../useRecorder'

export default function Record() {
  const { state, reset, elapsed, level, start, stop, paused, togglePause, recording } = useRecorder()
  const [replay, setReplay] = useState(false)
  const [file, setFile] = useState<File>()
  const [buffer, setBuffer] = useState<AudioBuffer>()
  const [url, setUrl] = useState('')
  const [error, setError] = useState('')
  const Icon = replay ? Wave : Mic

  useEffect(() => {
    if (!file) return
    const src = URL.createObjectURL(file)
    let cancelled = false
    decodeWav(file).then(audio => {
      if (!cancelled) {
        setUrl(src)
        setBuffer(audio)
      }
    }).catch(err => {
      if (!cancelled) setError(err instanceof DOMException ? 'Unable to decode this WAV.' : err.message)
    })
    return () => {
      cancelled = true
      URL.revokeObjectURL(src)
    }
  }, [file])

  function selectFile(next?: File) {
    reset()
    setFile(next)
    setBuffer(undefined)
    setUrl('')
    setError('')
  }
  const { phase, features } = state
  const active = phase === 'recording' || phase === 'stopping'
  const locked = phase === 'connecting' || phase === 'stopping'
  const status = {
    idle: !replay ? 'Ready to record' : !file || error ? 'Choose a WAV file' : buffer ? 'Ready to replay' : 'Loading WAV…',
    connecting: 'Connecting…',
    recording: replay ? (paused ? 'Paused' : 'Replaying audio') : features ? 'Receiving audio' : 'Waiting for audio…',
    stopping: 'Processing final samples…',
    done: state.interrupted ? 'Test interrupted' : 'Test complete',
  }[phase]

  return (
    <>
      <div className="mb-8 text-center">
        <div className="relative isolate mx-auto mt-5 mb-11 grid size-18 place-items-center rounded-2xl bg-linear-to-b from-[#d3e8df] to-[#c3ded3] text-accent">
          <span aria-hidden="true" className="absolute -inset-4 -z-10 rounded-full bg-accent/5 transition-transform duration-150 motion-reduce:transition-none"
            style={{ transform: phase === 'recording' && !paused ? `scale(${1 + Math.min(0.28, level * 0.5)})` : undefined }} />
          <span aria-hidden="true" className="absolute -inset-8 -z-20 rounded-full bg-accent/4" />
          {phase === 'recording' && !paused && [0, 1].map((i) => (
            <span key={i} aria-hidden="true" className="mic-ripple absolute -inset-4 -z-20 rounded-full bg-accent/15"
              style={{ animationDelay: `${i}s` }} />
          ))}
          <Icon className="size-11" />
        </div>
        <h1 className="text-3xl font-bold sm:text-4xl">{replay ? 'Test a WAV file' : 'Record and listen'}</h1>
        <p className="mt-2 text-muted">{replay ? 'Replay streams audio to the server at its original speed.' : 'Press Stop to listen back. The server analyzes your audio live without saving it.'}</p>
      </div>
      <div className="mx-auto max-w-3xl rounded-3xl border border-line bg-white p-5 shadow-xl shadow-ink/5">
        <div role="group" aria-label="Audio source" className="mb-5 grid grid-cols-2 gap-1 rounded-xl bg-paper p-1">
          {['Microphone', 'Test a WAV file'].map((label, index) => (
            <button key={label} aria-pressed={replay === Boolean(index)} disabled={active || locked}
              className="cursor-pointer rounded-lg py-2 font-semibold text-muted aria-pressed:bg-accent aria-pressed:text-white disabled:cursor-default"
              onClick={() => {
                if (replay === Boolean(index)) return
                selectFile()
                setReplay(Boolean(index))
              }}>{label}</button>
          ))}
        </div>
        {replay && (
          <div className="mb-5 space-y-3">
            <input aria-label="Choose WAV file" type="file" accept=".wav,audio/wav,audio/x-wav"
              className="w-full text-sm file:mr-3 file:cursor-pointer file:rounded-lg file:border file:border-line file:px-4 file:py-2 file:font-semibold"
              disabled={active || locked} onChange={e => selectFile(e.target.files?.[0])} />
            {error && <p role="alert" className="text-sm text-danger">{error}</p>}
            {buffer && !active && !locked && (
              <div className="flex flex-wrap items-center gap-3">
                <span className="text-sm text-muted">Play locally</span>
                <audio className="h-10 min-w-0 flex-1 basis-52" aria-label="Play locally" controls src={url} />
              </div>
            )}
            {buffer && <progress aria-label="Replay progress" className="block h-2 w-full accent-accent"
              value={elapsed} max={buffer.duration * 1000} />}
            <p className="text-xs text-muted">Up to 100 MiB. The 9-minute session limit includes pauses.</p>
          </div>
        )}
        <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <p role="status" className="font-semibold">{status}</p>
            <p className="text-sm tabular-nums text-muted">
              {active || buffer ? `${clock(elapsed)} / ${clock(buffer ? buffer.duration * 1000 : state.maxMs)}` : '16 kHz mono · 80 Mel bands'}
            </p>
          </div>
          <div className="flex gap-2">
            {replay && phase === 'recording' && (
              <button className="btn rounded-3xl px-5" onClick={() => void togglePause()}>{paused ? 'Resume' : 'Pause'}</button>
            )}
            <button className={`btn flex items-center gap-2 rounded-3xl px-6 py-3 ${active ? 'btn-danger' : 'btn-primary'}`}
              disabled={locked || (replay && !buffer)} onClick={() => active ? stop() : void start(buffer)}>
              {active ? <Square className="size-4" /> : <Icon className="size-5" />}
              {active ? 'Stop' : replay ? 'Replay' : recording ? 'Record again' : 'Start recording'}
            </button>
          </div>
        </div>
        {recording && !active && (
          <section className="mb-5 space-y-3 rounded-2xl border border-line p-4">
            <div className="flex items-center justify-between">
              <h2 className="font-semibold">Your recording</h2>
              <button className="btn btn-danger" onClick={reset}>Discard</button>
            </div>
            <audio className="w-full" aria-label="Your recording" controls src={recording} />
            <p className="text-sm text-muted">Available in this tab until you record again, switch sources or leave this page.</p>
          </section>
        )}
        {state.error && <p role="alert" className="mb-3 text-sm text-danger">{state.error}</p>}
        {state.limited && <p role="status">Reached the {clock(state.maxMs)} limit.</p>}
        <section aria-label="Server audio features" className="rounded-2xl bg-paper p-5">
          <h2 className="font-semibold">Mel spectrum</h2>
          <div aria-hidden="true" className="mt-4 flex h-32 items-end gap-px">
            {Array.from({ length: 80 }, (_, i) => (
              <div key={i} className="flex-1 rounded-t bg-accent transition-[height] duration-100"
                style={{ height: `${Math.max(2, Math.min(100, ((features?.bands[i] ?? -23) + 23) * 3))}%` }} />
            ))}
          </div>
          <div className="mt-1 flex justify-between text-xs text-muted"><span>Low frequency</span><span>High frequency</span></div>
          <dl className="mt-5 grid grid-cols-3 gap-2 border-t border-line pt-4 text-sm text-muted">
            {[
              ['Audio processed', ((features?.samples ?? 0) / 16000).toFixed(2) + ' s'],
              ['Feature frames', features?.frames ?? 0],
              ['Compute time', (features?.compute_ms ?? 0).toFixed(2) + ' ms'],
            ].map(([label, value]) => (
              <div key={label}><dt>{label}</dt><dd className="font-semibold tabular-nums text-ink sm:text-xl">{value}</dd></div>
            ))}
          </dl>
        </section>
      </div>
      <p className="mt-4 text-center text-sm text-muted">Speech recognition is still in development.</p>
    </>
  )
}
