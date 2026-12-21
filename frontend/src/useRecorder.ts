import { useEffect, useReducer, useRef, useState } from 'react'
import { capture, micError } from './audio/microphone'
import { previewSocket } from './audio/previewSocket'
import { playReplay } from './replay'
import { initial, reducer } from './recorderState'

interface Session {
  ctx: AudioContext
  socket?: ReturnType<typeof previewSocket>
  mic?: Awaited<ReturnType<typeof capture>>
  player?: ReturnType<typeof playReplay>
}

function release(session: Session, keep = false) {
  const wav = session.mic?.dispose(keep)
  session.player?.dispose()
  session.player = session.mic = undefined
  if (session.ctx.state !== 'closed') void session.ctx.close()
  return wav
}

export function useRecorder() {
  const [state, dispatch] = useReducer(reducer, initial)
  const [elapsed, setElapsed] = useState(0)
  const [level, setLevel] = useState(0)
  const [paused, setPaused] = useState(false)
  const [recording, setRecording] = useState('')
  const current = useRef<Session | null>(null)

  useEffect(() => () => {
    if (recording) URL.revokeObjectURL(recording)
  }, [recording])

  function dispose() {
    const session = current.current
    current.current = null
    if (session) {
      release(session)
      session.socket?.close()
    }
  }
  useEffect(() => dispose, [])

  function reset() {
    dispose()
    setRecording('')
    setElapsed(0)
    setLevel(0)
    setPaused(false)
    dispatch({ type: 'reset' })
  }

  async function start(buffer?: AudioBuffer) {
    reset()
    dispatch({ type: 'connect' })
    let session: Session | undefined
    try {
      const live: Session = { ctx: new AudioContext() }
      session = current.current = live
      const active = () => current.current === live
      function finish() {
        if (!active()) return
        dispatch({ type: 'stopping' })
        const wav = release(live, true)
        if (wav) setRecording(URL.createObjectURL(wav))
        live.socket?.stop()
      }
      await live.ctx.resume()
      if (!active()) return
      if (!buffer) {
        live.mic = await capture(live.ctx, {
          audio(pcm, ms, peak) {
            if (!active()) return
            live.socket?.audio(pcm)
            setElapsed(ms)
            setLevel(peak)
          },
          finish,
        })
        if (!active()) return void release(live)
      }
      const socket = previewSocket(event => {
        if (!active()) return
        dispatch(event)
        if (event.type === 'ready' && buffer && !live.player) {
          live.player = playReplay(live.ctx, buffer, {
            audio: socket.audio, pause: socket.pause, progress: setElapsed, finish,
          })
        }
        if (event.type === 'limit' || event.type === 'done') {
          const wav = release(live, event.type === 'limit')
          if (wav) setRecording(URL.createObjectURL(wav))
        }
      }, () => {
        if (!active()) return
        release(live)
        current.current = null
        setLevel(0)
        dispatch({ type: 'closed' })
      })
      live.socket = socket
    } catch (error) {
      if (session && session !== current.current) return
      dispose()
      dispatch({ type: 'error', message: buffer ? 'Could not start playback.' : micError(error) })
      dispatch({ type: 'closed' })
    }
  }

  function stop() {
    dispatch({ type: 'stopping' })
    setLevel(0)
    current.current?.player?.stop()
    current.current?.mic?.stop()
  }

  async function togglePause() {
    const player = current.current?.player
    if (!player) return
    if (paused) await player.resume()
    else await player.pause()
    if (current.current?.player === player) setPaused(!paused)
  }

  return { state, reset, elapsed, level, start, stop, paused, togglePause, recording }
}
