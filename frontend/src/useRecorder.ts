import { useEffect, useReducer, useRef, useState } from 'react'
import { capture, micError } from './audio/microphone'
import { previewSocket, type Language } from './audio/previewSocket'
import { playReplay } from './replay'
import { initial, reducer } from './recorderState'

import { RecorderSession } from './audio/recorderSession'

export function useRecorder() {
  const [state, dispatch] = useReducer(reducer, initial)
  const [elapsed, setElapsed] = useState(0)
  const [level, setLevel] = useState(0)
  const [paused, setPaused] = useState(false)
  const [recording, setRecording] = useState('')
  const current = useRef<RecorderSession | null>(null)

  useEffect(() => () => {
    if (recording) URL.revokeObjectURL(recording)
  }, [recording])

  function dispose() {
    const session = current.current
    current.current = null
    session?.dispose()
  }
  useEffect(() => dispose, [])

  function failStartup(message: string) {
    dispose()
    dispatch({ type: 'error', message })
    dispatch({ type: 'closed' })
  }

  function reset() {
    dispose()
    setRecording('')
    setElapsed(0)
    setLevel(0)
    setPaused(false)
    dispatch({ type: 'reset' })
  }

  async function start(buffer?: AudioBuffer, language?: Language) {
    reset()
    dispatch({ type: 'connect' })
    let session: RecorderSession | undefined
    try {
      const live = new RecorderSession()
      session = current.current = live
      const active = () => current.current === live
      function finish() {
        if (!active()) return
        dispatch({ type: 'stopping' })
        const wav = live.release(true)
        if (wav) setRecording(URL.createObjectURL(wav))
        live.socket?.stop()
      }
      const startMic = () => capture(live.ctx, {
        audio(pcm, ms, peak) {
          if (!active()) return
          if (!live.audio(pcm)) {
            return failStartup('Microphone startup buffer exceeded. Please retry.')
          }
          setElapsed(ms)
          setLevel(peak)
        },
        finish,
        failed(message) {
          if (!active()) return
          // Before the socket exists there is no close event to finish cleanup.
          if (!live.socket) return failStartup(message)
          dispatch({ type: 'error', message })
          finish()
        },
      })
      const connect = () => previewSocket(event => {
        if (!active()) return
        dispatch(event)
        if (event.type === 'ready' && buffer && !live.player) {
          const socket = live.socket!
          live.player = playReplay(live.ctx, buffer, {
            audio: socket.audio, pause: socket.pause, progress: setElapsed, finish,
          })
        }
        if (event.type === 'limit' || event.type === 'done') {
          const wav = live.release(event.type === 'limit')
          if (wav) setRecording(URL.createObjectURL(wav))
        }
      }, () => {
        if (!active()) return
        live.release()
        current.current = null
        setLevel(0)
        dispatch({ type: 'closed' })
      }, language ? 'transcribe' : 'features', language)
      await live.initialize(connect, buffer ? undefined : startMic)
    } catch (error) {
      if (session && session !== current.current) return
      failStartup(buffer ? 'Could not start playback.' : micError(error))
    }
  }

  function stop() {
    if (state.phase === 'connecting') return reset()
    dispatch({ type: 'stopping' })
    setLevel(0)
    current.current?.stop()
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
