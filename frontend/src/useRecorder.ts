import { useCallback, useEffect, useReducer, useRef, useState } from 'react'
import { playReplay } from './replay'
import { recordingWav } from './recording'
import { getPasscode } from './api'
import { initial, reducer } from './recorderState'
import type { ServerEvent } from './recorderState'

const MAX_EARLY_CHUNKS = 150 // 15 s; the server queues up to 20 s

interface Live {
  replay?: ReturnType<typeof playReplay>
  ws?: WebSocket
  ctx?: AudioContext
  stream?: MediaStream
  node?: AudioWorkletNode
}

function releaseAudio(live: Live) {
  live.replay?.dispose()
  live.replay = undefined
  live.stream?.getTracks().forEach((t) => t.stop())
  if (live.ctx && live.ctx.state !== 'closed') void live.ctx.close()
  live.stream = live.ctx = live.node = undefined
}

function micError(error: unknown): string {
  const name = error instanceof DOMException ? error.name : ''
  if (name === 'NotAllowedError') return 'Microphone access was blocked. Allow it and try again.'
  if (name === 'NotFoundError') return 'No microphone was found.'
  return 'Could not start the microphone.'
}

export function useRecorder() {
  const [state, dispatch] = useReducer(reducer, initial)
  const [elapsed, setElapsed] = useState(0)
  const [level, setLevel] = useState(0)
  const [paused, setPaused] = useState(false)
  const ref = useRef<Live>({})
  const [recording, setRecording] = useState('')
  useEffect(() => () => {
    if (recording) URL.revokeObjectURL(recording)
  }, [recording])

  const start = useCallback(async (buffer?: AudioBuffer) => {
    const live: Live = {}
    ref.current = live
    setRecording('')
    dispatch({ type: 'connect' })
    setElapsed(0)
    setPaused(false)
    try {
      live.ctx = new AudioContext()
      await live.ctx.resume()
      if (!buffer) {
        if (!navigator.mediaDevices) throw new Error('insecure context')
        await live.ctx.audioWorklet.addModule('/pcm-worklet.js')
        live.stream = await navigator.mediaDevices.getUserMedia({
          audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: false },
        })
      }
    } catch (error) {
      releaseAudio(live)
      dispatch({ type: 'error', message: buffer ? 'Could not start playback.' : micError(error) })
      dispatch({ type: 'closed' })
      return
    }
    if (ref.current !== live) return releaseAudio(live) // page was left meanwhile

    let early: ArrayBuffer[] | null = []
    const captured: ArrayBuffer[] = []
    function finishRecording() {
      if (!captured.length) return
      setRecording(URL.createObjectURL(recordingWav(captured)))
      captured.length = 0
    }
    const scheme = location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${scheme}://${location.host}/ws/transcribe`)
    ws.binaryType = 'arraybuffer'
    live.ws = ws
    ws.onopen = () =>
      ws.send(JSON.stringify({ type: 'start', passcode: getPasscode(), mode: 'features' }))
    ws.onmessage = (message) => {
      if (ref.current !== live) return
      const event = JSON.parse(message.data) as ServerEvent
      if (event.type === 'error' && event.code === 'passcode')
        window.dispatchEvent(new Event('passcode-required'))
      dispatch(event)
      if (event.type === 'limit') finishRecording()
      if (event.type === 'limit' || event.type === 'done') releaseAudio(live)
      if (event.type === 'done') ws.close(1000)
      if (event.type !== 'ready' || !early) return
      if (buffer && live.ctx) {
        live.replay = playReplay(live.ctx, buffer, ws, setElapsed, () => dispatch({ type: 'stopping' }))
      }
      for (const chunk of early) ws.send(chunk)
      early = null
    }
    if (live.stream) {
      const { ctx, stream } = live
      // Capture starts now; audio waits here until the server is ready.
      let sent = 0
      const node = new AudioWorkletNode(ctx, 'pcm-worklet', {
        channelCount: 1, channelCountMode: 'explicit', // mixes stereo to mono
      })
      live.node = node
      // Reduce low-frequency rumble without gating quiet syllables.
      const lowCut = ctx.createBiquadFilter()
      lowCut.type = 'highpass'
      lowCut.frequency.value = 75
      lowCut.Q.value = -3 // Web Audio high-pass Q is expressed in dB
      ctx.createMediaStreamSource(stream).connect(lowCut).connect(node)
      node.connect(ctx.destination) // outputs silence; keeps the graph running

      node.port.onmessage = ({ data }) => {
        if (ref.current !== live || !live.node) return
        if (data === 'flushed') {
          finishRecording()
          if (ws.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'stop' }))
          releaseAudio(live)
          return
        }
        const { pcm, level } = data as { pcm: ArrayBuffer; level: number }
        if (early) {
          if (early.length >= MAX_EARLY_CHUNKS) {
            dispatch({ type: 'error', message: 'Server took too long to connect. Please retry.' })
            releaseAudio(live)
            ws.close()
            return
          }
          early.push(pcm)
        } else if (ws.readyState === WebSocket.OPEN) ws.send(pcm)
        else return
        captured.push(pcm)
        sent += pcm.byteLength / 2
        setElapsed(sent / 16)
        setLevel(level)
      }
    }
    ws.onclose = () => {
      captured.length = 0
      releaseAudio(live)
      if (ref.current !== live) return
      setLevel(0)
      dispatch({ type: 'closed' })
    }
  }, [])

  const stop = useCallback(() => {
    dispatch({ type: 'stopping' })
    setLevel(0)
    if (ref.current.replay) return ref.current.replay.stop()
    const { node, ws } = ref.current
    if (node) node.port.postMessage('flush') // sends the last partial chunk, then "stop"
    else if (ws?.readyState === WebSocket.OPEN) ws.send(JSON.stringify({ type: 'stop' }))
  }, [])

  useEffect(
    () => () => {
      const live = ref.current
      ref.current = {}
      releaseAudio(live)
      live.ws?.close()
    },
    [],
  )

  async function togglePause() {
    const live = ref.current
    if (!live.replay) return
    if (paused) await live.replay.resume()
    else await live.replay.pause()
    if (ref.current === live && live.replay) setPaused(!paused)
  }

  const reset = () => {
    setRecording('')
    ref.current = {}
    setElapsed(0)
    dispatch({ type: 'reset' })
  }
  return { state, reset, elapsed, level, start, stop, paused, togglePause, recording }
}
