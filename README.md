# Speech to Text

A work in progress toward real-time multilingual transcription.
Dataset preparation and history read-aloud support Hindi, English, Kannada,
Telugu, Tamil, Malayalam, Bengali, Gujarati, Punjabi (Gurmukhi) and Odia.
Read-aloud switches voices by script and depends on device voices.

**The app can record, play back and analyze audio. It does not recognize words yet.**
The Gemini integration has been removed. The current preview uses our own
NumPy feature extractor and requires no transcription API key or model weights.

[Audio specifications](#audio-specifications) · [Performance](#performance) · [Run locally](#run-locally) · [API](#api)

## What works today

| In the app | What happens |
| --- | --- |
| **Record → Microphone** | Start recording, speak and press **Stop**. Listen to **Your recording**, discard it or record again. |
| **Record → Test a WAV file** | Choose a file. **Play locally** lets you listen in the browser. **Replay** sends audio through the same engine as the microphone while you listen. Pause, resume or stop at any point. |
| **Mel spectrum** | Watch the energy in 80 frequency bands change as the server processes the audio. The counters show the audio duration, feature frames and cumulative extraction time. |
| **History** | Add text manually, search titles and text, rename entries, edit or delete segments, and delete entries. Open an entry to copy, download or read it aloud using the device's available voices. |

### What gets saved

Microphone capture and **Replay** send audio to the Django server for processing.
The preview creates no database entry and does not save audio, features or text
on the server. **Play locally** and listening back after Stop use the browser
player without sending the audio again.

The browser keeps a temporary copy of your microphone recording until you
discard it, start another recording, switch sources or leave the page.
**History** stores text and metadata in the database independently of audio
previews. Existing transcripts remain available.

## Technology stack

| Layer | Tools in use | Responsibility |
| --- | --- | --- |
| Web app | React 19, TypeScript, Vite 8, Tailwind CSS, TanStack Query | Recording controls, spectrum display and transcript history |
| Browser audio | MediaDevices, Web Audio, AudioWorklet, HTML audio player | Microphone capture, conversion, WAV decoding and temporary playback |
| Server | Python 3.13, Django 6.1, Django REST Framework, Channels | History API, shared passcode and WebSocket sessions |
| Feature extraction | NumPy 2.2.6, Python `wave` and `time.perf_counter` | Log-Mel features, offline WAV replay and timings |
| Storage | SQLite locally, PostgreSQL via psycopg for deployment | Transcript metadata and text segments |
| Serving | Daphne during development, Uvicorn and WhiteNoise in Docker | ASGI requests, WebSockets and built frontend assets |
| Verification | unittest, pytest, Vitest, Ruff, Oxlint | Audio correctness, API and socket behavior, frontend logic and linting |

Exact dependencies are in [backend requirements](requirements.txt),
[engine requirements](speech_engine/requirements.txt) and the [frontend lockfile](frontend/package-lock.json).

## Code organization

| Change | Start here |
| --- | --- |
| Shared sample rate, chunk duration or Mel bin count | [format.json](speech_engine/format.json) feeds [Python](speech_engine/config.py) and [TypeScript](frontend/src/audio/format.ts). Rebuild the frontend and restart Django after changes. |
| Feature calculation or framing | [audio.py](speech_engine/audio.py) runs independently of Django. Create one `FeatureStream` per recording and call `finish()` after the last chunk. |
| Capture, playback or transport | [useRecorder](frontend/src/useRecorder.ts) coordinates [microphone capture](frontend/src/audio/microphone.ts), [WAV replay](frontend/src/replay.ts) and the [preview socket](frontend/src/audio/previewSocket.ts). |
| Audio UI | [Record](frontend/src/pages/Record.tsx) composes [WavInput](frontend/src/components/WavInput.tsx) and [FeaturePanel](frontend/src/components/FeaturePanel.tsx). |
| WebSocket messages and limits | [consumers.py](backend/transcriptions/consumers.py) handles authentication and socket lifecycle. [session.py](backend/transcriptions/session.py) owns buffering, pause, Stop and timeouts. |
| Preview or future recognition | [feature_preview.py](backend/transcriptions/feature_preview.py) sends temporary summaries. Implement the [recognizer interface](backend/transcriptions/transcriber.py) to use [recognition.py](backend/transcriptions/recognition.py) for interim events and saved segments. |
| History | [DRF views](backend/transcriptions/views.py) and [serializers](backend/transcriptions/serializers.py) handle saved text independently of recording. |

## Audio specifications

| Stage | Specification | What it means |
| --- | --- | --- |
| Sample rate | **16 kHz** | 16,000 samples per second after browser conversion |
| Channels and encoding | Mono, signed 16-bit PCM, little-endian | One channel, 2 bytes per sample, values from −32,768 to 32,767 |
| Raw audio rate | 256 kbit/s | 32,000 bytes/s or 1.92 MB/min before network overhead |
| Browser messages | 100 ms | 1,600 samples or 3,200 bytes each, with a shorter final message when needed |
| Microphone | 75 Hz high-pass filter | Reduces low rumble. Browser noise suppression and echo cancellation are requested, automatic gain is disabled where supported |
| Analysis window | 25 ms, 400 samples | Hamming window, no centered padding |
| Frame step | 10 ms, 160 samples | 15 ms overlap, 100 frame starts per second in steady state |
| Spectrum | 512-point real FFT | 257 frequency bins from 0 to 8 kHz, spaced 31.25 Hz apart |
| Features | 80 triangular Mel filters | Natural log of band energy floored at `1e-10`, stored as float32 |
| Session limits | 9 minutes, 3 concurrent sessions per process | Up to 17.28 MB of raw PCM per full session. Pauses count toward elapsed time |

The first 100 ms message produces **8 complete frames**. The engine keeps
the overlapping samples for the next message. Stop adds one right-padded
frame only when some audio is still uncovered. This is why multiplying
duration by 100 gives an approximate frame count.

## Performance

### Microphone observation

The following values came from one live recording. The server timed feature
extraction while audio arrived at microphone speed.

| Audio processed | Feature frames | Log-Mel values | Compute time | Real-time factor | Extraction speed |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 7.99 s | 798 | 63,840 | 32.51 ms | ≈ 0.00407 | ≈ 246× real time |

**32.51 ms** is the sum of extraction calls across the recording. It excludes
microphone capture, networking, queueing and rendering. A live recording
still takes 7.99 seconds to capture. These numbers cannot measure speech
clarity, word accuracy or how quickly text will appear.

### How to read the charts

- **Median total** measures the time to extract all frames and flush the tail.
- **p50 and p95** describe individual 100 ms messages. At p95, 95% of measured
  calls finished within the displayed time. The chart uses microseconds
  (1,000 µs = 1 ms). Compare against the 100,000 µs between messages.
- **Real-time factor (RTF)** is compute seconds divided by audio seconds.
  Below 1 means extraction kept up on average. **Speed** is its reciprocal.

The benchmark runs the [extractor](speech_engine/audio.py) directly without
playback delays. It repeats one second of seeded synthetic PCM (seed 42),
warms up for two seconds and measures five fresh streams per duration.
The total is the median of five runs. Message percentiles pool all five
runs and exclude the final flush. Back-to-back calls have different timing
from live capture, so compare benchmark runs with each other.

<!-- benchmark:start -->

### Latest extractor benchmark

2026-12-21 14:33:04 UTC · engine revision `39513d6` · Intel Core i5-1155G7 · Windows 11 AMD64 · Python 3.13.1 · NumPy 2.2.6

![Median extraction time and message timing by audio duration](docs/performance/timings.svg)

| Audio (s) | Messages | Frames | Median total (ms) | p50 (µs) | p95 (µs) | RTF | Speed |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 10 | 99 | 1.2012 | 116.0 | 134.65 | 0.0012012 | 832.5× |
| 10 | 100 | 999 | 13.9102 | 118.0 | 352.35 | 0.00139102 | 718.9× |
| 60 | 600 | 5999 | 91.7757 | 134.7 | 289.65 | 0.00152959 | 653.8× |
| 540 | 5400 | 53999 | 564.2764 | 95.5 | 248.7 | 0.00104496 | 957.0× |

### One-minute reference over time

Compare runs on the same machine under similar load. Lower times are better.

| UTC | Revision | Machine | Median total (ms) | p95 (µs) | Speed |
| --- | --- | --- | ---: | ---: | ---: |
| 2026-12-21 14:33:04 | `39513d6` | Intel Core i5-1155G7 | 91.7757 | 289.65 | 653.8× |
| 2026-12-21 14:10:00 | `39513d6` | Intel Core i5-1155G7 | 41.3319 | 95.42 | 1451.7× |

<!-- benchmark:end -->

### Update the performance history

From the project root with the virtual environment active, replace the example
CPU label with your machine's processor name and run

```sh
python -m scripts.benchmark_audio --machine "Intel Core i5-1155G7"
```

This appends four rows to the [measurement history](docs/performance/history.csv),
updates the charts and refreshes the tables above. The revision gets a
`-modified` suffix if the engine has uncommitted changes. Run
`python -m scripts.benchmark_audio --render` to regenerate the report from
existing data. No recordings, passcodes or transcripts enter the benchmark.

## Run locally

Use Python 3.13 and Node.js 22. SQLite is enough for development. There is no
Redis or separate inference service to start.

From the repository root in PowerShell, start Django in the first terminal.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
Set-Location backend
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Daphne handles WebSockets under `runserver`. On macOS or Linux, activate with
`source .venv/bin/activate`, copy `.env.example` to `.env` if needed and use
`cd backend` before running the Django commands.

In a second terminal, start Vite from the repository root.

```sh
cd frontend
npm ci
npm run dev
```

Open [localhost:5173](http://localhost:5173). Vite proxies `/api` and `/ws`
to Django. Allow microphone access when prompted. For a quick check, speak for
a few seconds, stop and listen back. The frame count should increase during
recording, and History should remain unchanged.

### Configuration

| Setting | Behavior |
| --- | --- |
| `DEBUG` | The example file uses `1` for local development. The default without it is `0`. |
| `DATABASE_URL` | Leave empty in development for SQLite or set a PostgreSQL connection URL. |
| `APP_PASSCODE` | Shared by all users. An empty value in debug mode disables the passcode check. |
| `SECRET_KEY` | Set a private Django secret for production. |
| `ALLOWED_HOSTS` | Comma-separated hostnames. Defaults to `localhost,127.0.0.1`. |
| `ENABLE_FEATURE_PREVIEW` | Defaults to `1`. Set to `0` to disable server-side audio preview. |

When `DEBUG=0`, Django requires `SECRET_KEY`, `APP_PASSCODE` and `DATABASE_URL`.
Keep credentials in the environment or the ignored `.env` file.

## How audio moves through the app

```text
React + TypeScript
  Microphone → AudioWorklet ─┐
  WAV file → Web Audio ──────┴─→ 16 kHz mono PCM, 100 ms per message
                                      ↓ WebSocket
                              Django Channels
                                      ↓ worker thread
                              speech_engine.audio
                                      ↓
                              Mel bands and timing → React
```

- For **Replay**, the browser decodes WAV files up to 100 MiB and nine minutes,
  resamples to 16 kHz and mixes channels to mono. The playback clock determines
  which samples to send. Stop includes the last partial chunk.
- Each session has a separate buffer. Extraction runs in a worker thread.
  Each bar shows the peak log energy for one band in the latest nonempty batch.

### Standalone WAV replay

To test the extractor without Django or a microphone, put a mono 16 kHz
16-bit PCM WAV at `samples/test.wav`. Run from the repository root with the
virtual environment active. The first command is only needed for an engine-only
installation.

```sh
python -m pip install -r speech_engine/requirements.txt
python -m speech_engine.replay samples/test.wav --verbose
python -m speech_engine.replay samples/test.wav --fast
```

The CLI simulates microphone delivery without playing sound. `--verbose`
prints per-message timing. `--fast` skips playback delays. Both report sample,
message and frame counts, final flush frames, wall time and compute time.

## API

See [interactive REST documentation](http://127.0.0.1:8000/api/docs).
Use the `X-Passcode` header for protected REST calls.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Health check |
| GET, POST | `/api/transcriptions` | List with `search` and `page`, or create with `title` and optional `text` |
| GET, PATCH, DELETE | `/api/transcriptions/{id}` | Read, rename or delete an entry |
| PATCH, DELETE | `/api/transcriptions/{id}/segments/{segment_id}` | Edit text or delete a segment |

### WebSocket preview

1. Connect to `/ws/transcribe`. Send `{"type":"start","mode":"features","passcode":"..."}`.
2. Wait for `ready` with `max_ms`. Send binary PCM16LE audio, normally 3,200 bytes per message.
3. Read `features` events with cumulative `samples`, `frames`, `compute_ms` and the latest `bands`.
4. Optionally send `{"type":"pause"}`. The next audio chunk resumes processing.
5. Send `{"type":"stop"}` after the last samples. Wait for the final update and `done`, then close with code 1000. The server closes after two seconds if the client leaves the socket open.

The server can also emit `limit` or `error`. Preview IDs are null. The default
limits are three simultaneous sessions per process, nine minutes per session
including pauses, and 20 seconds without audio unless paused.

## Tests and checks

Run each block from the repository root. Activate the Python environment first.

```sh
python -m unittest discover -s speech_engine -t .
cd backend
python -m pytest -q
python manage.py check
```

```sh
cd frontend
npm test
npm run lint
npm run build
```

The engine tests compare streaming frames with an offline reference across
arbitrary splits, silence and short tails. Django tests cover history, access,
session isolation, pause, limits and shutdown. Frontend tests cover microphone
gain, chunk timing, partial audio and recorder state. Backend tests use SQLite
unless `TEST_DATABASE_URL` is set.

## Deployment target

The Dockerfile builds the React app and packages Django, Uvicorn and the local
extractor. For Render, configure the production settings above, use a direct
Neon PostgreSQL connection for `DATABASE_URL` and set the health check to
`/api/health`. Use HTTPS for microphone access outside localhost. Start with
one instance because the session counter is process-local.

The Docker build, PostgreSQL and hosted deployment still need verification.

## Next steps

The [dataset guide](docs/DATASET.md) covers recording multilingual clips,
checking speaker splits and building a versioned manifest and tokenizer.
The first real recordings still need a listening audit. Model training,
streaming decoding and automatic transcript saving are still ahead.

See the [streaming ASR plan](docs/STREAMING_ASR_PLAN.md) and
[free cloud setup](docs/FREE_CLOUD_SETUP.md). Keep private audio under
`samples/` and datasets, checkpoints and run logs under `asr_artifacts/`.
Both directories are excluded from Git and the Docker build context.
