import { useState } from 'react'
import { EvaluationPanel, Scores } from './Evaluate'
import { BINS, RATE } from '../audio/format'
import type { Language } from '../audio/previewSocket'
import { FeaturePanel } from '../components/FeaturePanel'
import { WavInput } from '../components/WavInput'
import { clock } from '../clock'
import { Mic, Square, Wave } from '../icons'
import { useRecorder } from '../useRecorder'

export default function Record({ evaluation = false }: { evaluation?: boolean }) {
  const { state, reset, elapsed, level, start, stop, paused, togglePause, recording } = useRecorder()
  const [replay, setReplay] = useState(false)
  const [transcribe, setTranscribe] = useState(evaluation)
  const [language, setLanguage] = useState<Language>(evaluation ? 'hi' : 'auto')
  const [buffer, setBuffer] = useState<AudioBuffer>()
  const Icon = replay ? Wave : Mic
  function clearFile() {
    reset()
    setBuffer(undefined)
  }
  const { phase, features } = state
  const active = phase === 'recording' || phase === 'stopping'
  const locked = phase === 'connecting' || phase === 'stopping'
  const status = {
    idle: !replay ? 'Ready to record' : buffer ? 'Ready to replay' : 'Choose a WAV file',
    connecting: 'Connecting…',
    recording: transcribe ? 'Transcribing…' : replay ? (paused ? 'Paused' : 'Replaying audio') : features ? 'Receiving audio' : 'Waiting for audio…',
    stopping: 'Processing final samples…',
    done: state.interrupted ? 'Recording interrupted' : transcribe ? 'Transcription complete' : 'Test complete',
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
        <h1 className="text-3xl font-bold sm:text-4xl">{evaluation ? 'Model evaluation' : replay ? 'Test a WAV file' : 'Record and listen'}</h1>
        {evaluation && <p className="mt-2">Record a short sentence or replay a WAV, then compare what you said with the original transcript.</p>}
        <p className="mt-2 text-muted">{transcribe ? 'Final text is saved in History. Audio is not saved on the server.' : replay ? 'Replay streams audio to the server at its original speed.' : 'Press Stop to listen back. The server analyzes your audio live without saving it.'}</p>
      </div>
      <div className="mx-auto max-w-3xl rounded-3xl border border-line bg-white p-5 shadow-xl shadow-ink/5">
        <div role="group" aria-label="Audio source" className="mb-5 grid grid-cols-2 gap-1 rounded-xl bg-paper p-1">
          {['Microphone', 'Test a WAV file'].map((label, index) => (
            <button key={label} aria-pressed={replay === Boolean(index)} disabled={active || locked}
              className="cursor-pointer rounded-lg py-2 font-semibold text-muted aria-pressed:bg-accent aria-pressed:text-white disabled:cursor-default"
              onClick={() => {
                if (replay === Boolean(index)) return
                clearFile()
                setReplay(Boolean(index))
              }}>{label}</button>
          ))}
        </div>
        {!evaluation && <label className="mb-5 flex items-center gap-3 font-semibold">
          <input type="checkbox" checked={transcribe} disabled={active || locked}
            className="size-5 accent-accent" onChange={event => {
              reset()
              setTranscribe(event.target.checked)
            }} />
          Transcribe live and save to History
        </label>}
        {transcribe && (
          <div className="mb-5 space-y-2">
            <label className="block font-semibold">Spoken language
              <select className="field mt-1" value={language} disabled={active || locked}
                onChange={event => { reset(); setLanguage(event.target.value as Language) }}>
                <option value="auto">Hindi + English (Hinglish)</option>
                <option value="hi">Hindi only</option>
                <option value="en">English only</option>
              </select>
            </label>
            <p className="text-sm text-muted">
              Experimental local model. Many words may be wrong. Review and edit the result in History.
            </p>
          </div>
        )}
        {replay && (
          <WavInput busy={active || locked} elapsed={elapsed} onSelect={clearFile}
            buffer={buffer} onDecoded={setBuffer} />
        )}
        <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
          <div>
            <p role="status" className="font-semibold">{status}</p>
            <p className="text-sm tabular-nums text-muted">
              {active || buffer ? `${clock(elapsed)} / ${clock(buffer ? buffer.duration * 1000 : state.maxMs)}` : `${RATE / 1000} kHz mono · ${BINS} Mel bands`}
            </p>
          </div>
          <div className="flex gap-2">
            {replay && !transcribe && phase === 'recording' && (
              <button className="btn rounded-3xl px-5" onClick={() => void togglePause()}>{paused ? 'Resume' : 'Pause'}</button>
            )}
            <button className={`btn flex items-center gap-2 rounded-3xl px-6 py-3 ${active ? 'btn-danger' : 'btn-primary'}`}
              disabled={phase === 'stopping' || (replay && !buffer)} onClick={() => active || locked ? stop() : void start(buffer, transcribe ? language : undefined)}>
              {active ? <Square className="size-4" /> : <Icon className="size-5" />}
              {phase === 'connecting' ? 'Cancel' : active ? 'Stop' : replay ? 'Replay' : recording ? 'Record again' : 'Start recording'}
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
        {transcribe ? (
          <section className="rounded-2xl border border-line bg-paper p-4">
            <div className="flex items-center justify-between gap-2">
              <h2 className="font-semibold">Live transcript</h2>
              {phase === 'done' && state.id && (
                <a className="font-semibold text-accent underline" href={`/history/${state.id}`}>Open in History</a>
              )}
            </div>
            <p aria-live="polite" className="mt-3 min-h-24 whitespace-pre-wrap wrap-anywhere text-lg leading-relaxed">
              {state.finals.map(segment => <span key={segment.id}>{segment.text} </span>)}
              <span className="text-muted">{state.interim || (!state.finals.length && (
                phase === 'done' ? 'No speech was recognized.' : 'Recognized words will appear here.'
              ))}</span>
            </p>
          </section>
        ) : <FeaturePanel features={features} />}
      </div>
      {evaluation && <>
        <EvaluationPanel id={phase === 'done' && !state.interrupted ? state.id : null} />
        <Scores />
      </>}
    </>
  )
}
