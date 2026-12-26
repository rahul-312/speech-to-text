# Speech to Text

A work in progress toward real-time multilingual transcription.
Dataset preparation and history read-aloud support Hindi, English, Kannada,
Telugu, Tamil, Malayalam, Bengali, Gujarati, Punjabi (Gurmukhi) and Odia.
Read-aloud switches voices by script and depends on device voices.

**Experimental live transcription is available with the local TinyCTC bundle.**
On the Record page, check **Transcribe live and save to History**, choose
Hindi, English or mixed speech and start recording or replay a WAV.
Expect frequent errors. Review the text before using it.
Preview remains the default and works without model weights or an API key.
See [local model setup and results](docs/TINY_CTC.md#local-live-transcription).

For local research, see [dataset preparation](docs/DATASET.md) and the
[tiny Conformer training and cached inference check](docs/TINY_CTC.md).
The training check uses generated tones by default and runs separately from the app.

[Audio specifications](#audio-specifications) · [Performance](#performance) · [Run locally](#run-locally) · [API](#api)

## What works today

| In the app | What happens |
| --- | --- |
| **Record → Microphone** | Start recording, speak and press **Stop**. Listen to **Your recording**, discard it or record again. |
| **Record → Test a WAV file** | Choose a file. **Play locally** lets you listen in the browser. **Replay** sends audio through the same engine as the microphone. Pause and resume are available in preview mode. |
| **Mel spectrum** | Watch the energy in 80 frequency bands change as the server processes the audio. The counters show the audio duration, feature frames and cumulative extraction time. |
| **History** | Add text manually, search titles and text, rename entries, edit or delete segments, and delete entries. Open an entry to copy, download or read it aloud using the device's available voices. |

### What gets saved

Microphone capture and **Replay** send audio to the Django server for processing.
With transcription enabled, Django saves text segments in the signed-in
account's History. The server keeps no audio recording. Discarding local
playback leaves the saved transcript in History.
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
| Server | Python 3.13, Django 6.1, Django REST Framework, Channels | Owner-scoped history and Django session authentication |
| Feature extraction | NumPy 2.2.6, Python `wave` and `time.perf_counter` | Log-Mel features, offline WAV replay and timings |
| Optional research tools | PyTorch 2.16.0+cpu, soundfile 0.13.1 and Hugging Face Datasets | Local training, cached inference, dataset streaming and conversion outside the web app |
| Storage | PostgreSQL via psycopg, optional SQLite for tests | Transcript metadata and text segments |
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
| Preview and recognition | [feature_preview.py](backend/transcriptions/feature_preview.py) sends temporary summaries. The [local recognizer](backend/transcriptions/transcriber.py) supplies [recognition.py](backend/transcriptions/recognition.py) with interim events and saved segments. |
| History | [DRF views](backend/transcriptions/views.py) and [serializers](backend/transcriptions/serializers.py) handle saved text independently of recording. |
| Speech research | [Model](speech_engine/model.py), [training](speech_engine/training.py) and [streaming inference](speech_engine/streaming.py) run independently of Django. |

## Custom ASR experiment

The local Conformer starts from random weights. Training runs outside the recording UI.
The experiments use no hosted recognition services or pretrained models.

### Hindi minibatch experiment

The [IndicVoices pilot](docs/DATASET.md#expanded-hindi-training-pilot)
uses 294 training clips (35 min 27 s, 67 speakers) and 44 validation
clips (5 min 47 s, 14 other speakers). Audio hashes, speaker IDs and
normalized transcripts are disjoint across these local splits. Labels
received automated checks only. The official validation split stays unused.

After ten CPU epochs with batches of four (740 updates), mean training
loss fell from 4.248 to 2.907. The final checkpoint still struggles to
recognize words even on the training data.

| Split | Exact transcripts | Empty predictions | CER | WER |
| --- | ---: | ---: | ---: | ---: |
| Training, full inference | 0/294 | 6 | 75.90% | 98.51% |
| Validation, cached streaming | 0/44 | 0 | 76.61% | 98.86% |

Cached and full inference produced identical token sequences on all 44
validation clips. The largest absolute logit difference was 4.77 × 10⁻⁶.
Epoch eight had the lowest validation WER (96.47%). This run retained
only epoch ten. The trainer now saves a separate best checkpoint.
Common Voice below uses a different evaluation set.

### Learning-rate comparison

The [controlled diagnostic](docs/TINY_CTC.md#four-speaker-learning-diagnostic)
repeated four 5–9 second training clips for 300 updates and scored four
other speakers. Both runs reproduced three training clips exactly and
zero validation clips. The table compares final scores with the checkpoint
selected by validation WER, using CER to break ties.

| Rate | Final training CER | Final validation CER | Final validation WER | Selected update | Selected validation CER | Selected validation WER |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Constant | 0.77% | 81.73% | 114.29% | 121 | 83.76% | 100% |
| Cosine decay | 0.38% | 82.74% | 100% | 172 | 80.71% | 100% |

Insertions can push WER above 100%. Both selected checkpoints matched
full inference in cached decoding on all four clips. The model can memorize
longer examples with enough repetitions. This small comparison gives no
clear reason to change the default rate for the full dataset.

### First human speech experiment

The [Common Voice Hindi 28 pilot](docs/DATASET.md#common-voice-hindi-28-pilot)
uses four short training clips from one speaker (4.00 s) and two development
clips from two other speakers (3.67 s). Both runs used 300 CPU steps, seed 42,
239,128 parameters and a training-only character vocabulary. The cached
decoder produced the following results.

| Audio preparation | Training exact | Training CER | Validation exact | Validation CER | Validation WER |
| --- | ---: | ---: | ---: | ---: | ---: |
| Converted to 16 kHz PCM16 | 1/4 | 14.29% | 0/2 | 89.29% | 100% |
| Also removed leading zero samples | 4/4 | 0% | 0/2 | 89.29% | 100% |

The second run made zero errors over 35 training characters and 9 words.
On the development clips it made 25 character edits over 28 characters
and 6 word edits over 6 words. This checks learning and replay on a tiny
batch. Two short clips cannot establish general Hindi accuracy. The official
test split remains unused.

The [cache check](docs/TINY_CTC.md#verify-cached-inference) compared the
second checkpoint against full-clip inference with the same attention mask.

| Hindi split | Speakers | Exact transcripts | Character edits | Word edits | Matching token sequences across inference modes | Maximum absolute logit difference |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Training | 1 | 4/4 | 0/35 | 0/9 | 4/4 | 3.815 × 10⁻⁶ |
| Validation | 2 | 0/2 | 25/28 | 6/6 | 2/2 | 2.861 × 10⁻⁶ |

### Separate recordings staged for review

| Source | Clips | Speakers | Duration | 80-bin log-Mel frames | Proposed split |
| --- | ---: | ---: | ---: | ---: | --- |
| [Mini LibriSpeech](https://www.openslr.org/31/) English | 20 | 5 | 4 min 18.995 s | 25,874 | 12 train, 4 validation, 4 test |
| [Google FLEURS](https://huggingface.co/datasets/google/fleurs) Hindi | 239 | Unknown | 42 min 45.120 s | 256,273 | Validation |
| [AI4Bharat IndicVoices](docs/DATASET.md#indicvoices-hindi-listening-pilot) Hindi | 16 | 11 | 59.932 s | 5,977 | Training candidates |
| **Total** | **275** | **Unknown** | **48 min 4.047 s** | **288,124** | **28 train, 243 validation, 4 test** |

These earlier samples were separate from the Common Voice experiment.
Seven IndicVoices clips recur in the larger pilot, five in training and
two in validation. All 275 WAVs passed PCM hash,
duration and finite-feature checks. No PCM hashes repeated across these
clips and the six trimmed Common Voice recordings. In FLEURS, six labels
need script review and three recordings reached full scale.
These flags guide listening checks. Every audio and transcript pair still
needs listening review. FLEURS lacks
speaker IDs. The [dataset guide](docs/DATASET.md) covers source credits,
licenses, conversion and the requirements for a training release.
Generate [offline listening pages](docs/DATASET.md#listen-offline) to check
the flagged clips first. Use the [checkpoint evaluator](docs/TINY_CTC.md#score-a-checkpoint)
to measure character and word errors by language after training.

### Model and training results

| Component | Local CPU experiment |
| --- | --- |
| Encoder | 2 causal Conformer blocks, width 64, 4 attention heads, 4× temporal subsampling |
| Input | 80 log-Mel bins per 10 ms step, normalized using training-only means and standard deviations |
| Streaming | 16 input frames per 160 ms chunk, up to 16 cached attention steps and 6 convolution steps per block |
| Training | AdamW, CTC loss, learning rate 0.002, seed 42, 237,763 trainable parameters with the two-character tone vocabulary |
| Decoder | Incremental greedy CTC with blank removal and repeat handling across chunks |
| Result | 2 of 2 training sequences decoded exactly at step 100 and again after 10 resumed steps and checkpoint reload |

Follow the [CPU setup and training instructions](docs/TINY_CTC.md) first.
Run these commands from the repository root with a fresh checkpoint path.

```sh
python -m speech_engine.training asr_artifacts/tones.pt --steps 100
python -m speech_engine.training asr_artifacts/tones.pt --resume --steps 10
```

The checkpoint stores weights, optimizer state, step count, vocabulary,
normalization statistics and a training data fingerprint. For reviewed
speech, use [minibatch training](docs/TINY_CTC.md#train-on-reviewed-speech)
with `--epochs 5 --batch-size 4`. Clips can be up to 20 seconds each.
Features load on demand. Each epoch saves a checkpoint and reports CER
and WER by language when validation clips are available.
Datasets and checkpoints stay outside Git and Docker.

### Cached inference benchmark

On one CPU thread, processing 1,000 generated feature frames in 16-frame
updates took **485.2 ms** when recomputing each prefix and **105.6 ms**
with caching, a **4.59× speedup**. These are median totals for a full sequence
over five timed runs after one warm-up. The maximum absolute difference in
output logits was below 0.000003. This measures encoder and output-head
compute only. It excludes audio extraction, networking, decoding and UI time.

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
| Session limits | 9 minutes, 3 concurrent sessions across workers | Up to 17.28 MB of raw PCM per full session. Pauses count toward elapsed time |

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

2026-12-23 16:02:28 UTC · engine revision `98cd418-modified` · Intel Core i5-1155G7 · Windows 11 AMD64 · Python 3.13.1 · NumPy 2.2.6

![Median extraction time and message timing by audio duration](docs/performance/timings.svg)

| Audio (s) | Messages | Frames | Median total (ms) | p50 (µs) | p95 (µs) | RTF | Speed |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 10 | 99 | 3.5073 | 313.75 | 565.16 | 0.0035073 | 285.1× |
| 10 | 100 | 999 | 35.0416 | 300.3 | 625.69 | 0.00350416 | 285.4× |
| 60 | 600 | 5999 | 199.4367 | 294.3 | 562.45 | 0.00332395 | 300.8× |
| 540 | 5400 | 53999 | 1813.2089 | 297.7 | 598.6 | 0.00335779 | 297.8× |

### One-minute reference over time

Compare runs on the same machine under similar load. Lower times are better.

| UTC | Revision | Machine | Median total (ms) | p95 (µs) | Speed |
| --- | --- | --- | ---: | ---: | ---: |
| 2026-12-23 16:02:28 | `98cd418-modified` | Intel Core i5-1155G7 | 199.4367 | 562.45 | 300.8× |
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
existing data. No recordings, credentials or transcripts enter the benchmark.

## Run locally

Use Python 3.13, Node.js 22 and PostgreSQL. All workers must use the same
database, Django secret and recording limit. No Redis service is required.
For a fresh project, provision a PostgreSQL database and set DATABASE_URL
in .env before running migrations. SQLite is available for isolated debug
runs and tests. It does not provide PostgreSQL row locking.

From the repository root in PowerShell, start Django in the first terminal.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements-dev.txt
if (!(Test-Path .env)) { Copy-Item .env.example .env }
Set-Location backend
python manage.py migrate
# For a new installation only
python manage.py createsuperuser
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
to Django. Sign in and allow microphone access when prompted. For a quick check, speak for
a few seconds, stop and listen back. The frame count should increase during
recording, and History should remain unchanged.

### Configuration

| Setting | Behavior |
| --- | --- |
| `DEBUG` | The example file uses `1` for local development. The default without it is `0`. |
| `DATABASE_URL` | Leave empty in development for SQLite or set a PostgreSQL connection URL. |
| `LOGIN_ATTEMPTS` | Failed attempts per account and per client address in 60 seconds. Defaults to 10. |
| `SECRET_KEY` | Set a private Django secret for production. |
| `ALLOWED_HOSTS` | Comma-separated hostnames. Defaults to `localhost,127.0.0.1`. |
| `ENABLE_FEATURE_PREVIEW` | Defaults to `1`. Set to `0` to disable server-side audio preview. |

When `DEBUG=0`, Django requires `SECRET_KEY` and a PostgreSQL `DATABASE_URL`.
Keep credentials in the environment or the ignored `.env` file.

### Database operations

Use a separate database role for the application. Back up the database before
applying migrations to an existing deployment. Retire older workers before
cutting over from shared credentials. All workers should share SECRET_KEY,
DATABASE_URL and MAX_CONCURRENT_RECORDINGS. Configure ingress limits for
pending connections. If using a project-local PostgreSQL cluster initialized
under .local/pgdata on Windows, start it from the repository root after a reboot.

~~~powershell
pg_ctl -D .local/pgdata -l .local/postgres.log -w start
~~~

Run this only when the cluster is stopped. Use pg_ctl -D .local/pgdata status
to check it. Keep the cluster, credentials and database backups outside
version control. Use Django admin to change the initial administrator password.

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
Sign in with a Django account. Administrators can provision users at
/admin/auth/user/ on the Django origin. Public registration is disabled.
Users see only their own history through the API, including search and
segment operations. The Django admin remains a privileged management surface.
Existing rows without an owner are hidden until a trusted administrator
reviews them and assigns an owner. Account deletion is protected while
transcripts still reference the user.

GET /api/session sets the CSRF cookie and returns the current username or null.
POST form fields username and password to /api/session. Include the current
csrftoken cookie value in X-CSRFToken on each unsafe method, including login
and DELETE /api/session to log out. Login rotates the CSRF token. The browser
sends the HttpOnly sessionid cookie on same-origin requests and WebSocket
handshakes. Never include account credentials in socket messages.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/health` | Health check |
| GET, POST | `/api/transcriptions` | List with `search` and `page`, or create with `title` and optional `text` |
| GET, PATCH, DELETE | `/api/transcriptions/{id}` | Read, rename or delete an entry |
| PATCH, DELETE | `/api/transcriptions/{id}/segments/{segment_id}` | Edit text or delete a segment |

### WebSocket transcription

Send `{"type":"start","mode":"transcribe","language":"auto"}` to
`/ws/transcribe` and wait for `ready` with the history ID. Language
`auto` permits both scripts. Use `hi` or `en` to restrict the decoder.
Stream the same PCM as preview. Replace the draft on each `interim`,
append each saved `final.segment` once and clear the draft. Send
`{"type":"stop"}` to flush the last utterance and wait for `done`.
If PyTorch or the checkpoint is missing, the application reports an error
before creating a history entry.

### WebSocket preview

1. Connect to `/ws/transcribe`. Send `{"type":"start","mode":"features"}`.
2. Wait for `ready` with `max_ms`. Send binary PCM16LE audio, normally 3,200 bytes per message.
3. Read `features` events with cumulative `samples`, `frames`, `compute_ms` and the latest `bands`.
4. Optionally send `{"type":"pause"}`. The next audio chunk resumes processing.
5. Send `{"type":"stop"}` after the last samples. Wait for the final update and `done`, then close with code 1000. The server closes after two seconds if the client leaves the socket open.

The server can also emit `limit` or `error`. Preview IDs are null. The default
limits are three simultaneous sessions across all workers, nine minutes per session
including pauses, and 20 seconds without audio unless paused.

## Tests and checks

Local verification for the initial Conformer experiment used the optional
training and audio dependencies. The default environment skips tests that
require those libraries.

| Check | Result |
| --- | --- |
| Speech engine | 49 passed with optional dependencies |
| Backend with SQLite | 66 passed with local replay fixture, 3 PostgreSQL-specific tests skipped |
| Frontend | 44 passed |
| Ruff, Oxlint, TypeScript and Vite production build | Passed |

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

## Input limits and interruption handling

- The ASGI API accepts bodies up to 1 MiB. Titles allow 200 characters.
  Manual transcript text and segment edits allow 100,000 characters. Edit
  existing text through the segment endpoint. Transcript PATCH accepts a title.
- WAV replay accepts mono or stereo PCM or float, with a data header in the
  first MiB. The file and duration caps are 100 MiB and nine minutes.
- Each worker accepts up to `MAX_PENDING_SOCKETS` (32) authenticated pending
  connections for 15 seconds each. Controls have an 8,192-character cap.
  Three malformed controls close the connection. `AUDIO_QUEUE_SIZE` (200)
  bounds queued items. `AUDIO_IO_TIMEOUT` (15 seconds) bounds each audio
  send and finish. A slow client may receive fewer intermediate summaries.
- On normal Stop the preview client checks `done.samples` against sent PCM.
  Feature events include `queue_depth` and `backpressure`. The final event
  includes `peak_queue` and `max_send_ms`. Interrupted previews cannot resume.
  During recognition, finalized segments remain saved on disconnect.
- Logging out invalidates the database session and clears cached history.
  Same-origin tabs recheck the session. Active sockets revalidate at renewal.

## Deployment target

The Dockerfile builds the React app and packages Django, Uvicorn and the local
extractor. For Render, configure the production settings above, use a direct
Neon PostgreSQL connection for `DATABASE_URL` and set the health check to
`/api/health`. With DEBUG=0 the server redirects HTTP to HTTPS, sends HSTS
for one hour and requires WSS. Terminate TLS at the ingress and configure
`FORWARDED_ALLOW_IPS` with the trusted proxy IPs or CIDRs. Uvicorn defaults
to loopback. The proxy must overwrite X-Forwarded-Proto and supply the real
client in X-Forwarded-For. Block direct access to the container. Confirm the
public health URL redirects once from HTTP, returns 200 on HTTPS and sends
`Strict-Transport-Security: max-age=3600`. Check WSS from the same origin.

The Docker entrypoint runs migrations once before starting Uvicorn workers.
Set `WEB_CONCURRENCY` (default 1) and `MAX_CONCURRENT_RECORDINGS` (default
3 across the deployment) to fit available CPU and RAM. Each recording claims
a numbered database slot. The worker renews it every 15 seconds, verifies
the account session and releases it at shutdown. If a worker crashes, its slot
expires after 45 seconds. The local cap also guards each worker.
Startup recovery skips recordings younger than the maximum session duration
plus flush time and a minute of grace. Run `python manage.py mark_interrupted`
after this interval to recover recently crashed sessions if required.

Failed login attempts share PostgreSQL counters across workers, keyed by
client address and account. The session API returns 429 with Retry-After
when either limit is reached. A targeted account can be temporarily blocked
even from another address. Rejected attempts do not extend the account window.
Apply [WebSocket connection limits at the ingress](docs/INGRESS.md).
Periodically run python manage.py clearsessions to discard
expired database sessions. Session lifetime is 12 hours.

Run `python -m scripts.check_container` with Docker available. It builds a
temporary image, runs two workers with disposable PostgreSQL and no external
network, checks redirects, HSTS, history and SPA delivery, exercises three
streams for one minute, then removes the container and image tag.
For local Uvicorn tests with loopback proxy trust and CHECK_USERNAME and CHECK_PASSWORD exported,
run `python -m scripts.check_streaming --clients 3 --seconds 60`. This
simulates forwarded HTTPS on loopback. It does not test TLS negotiation.
For physical device verification, record on localhost, check the spectrum
and playback, unplug the mic and confirm the session releases the device.

## Next steps

The [dataset guide](docs/DATASET.md) covers recording multilingual clips,
checking speaker splits and building a versioned manifest and tokenizer.
Review the IndicVoices labels by ear and compare [training-only augmentation](docs/TINY_CTC.md#training-only-augmentation)
against the baseline on the 294-clip split. The [ten-hour importer](docs/DATASET.md#ten-hour-hindi-corpus-importer)
has passed an offline trial. The full download is pending. Collect reviewed English
and code-switched speech. Measure live recognition on unseen speakers
and physical microphones before relying on saved transcripts.

See the [streaming ASR plan](docs/STREAMING_ASR_PLAN.md) and
[free cloud setup](docs/FREE_CLOUD_SETUP.md). Keep private audio under
`samples/` and datasets, checkpoints and run logs under `asr_artifacts/`.
Both directories are excluded from Git and the Docker build context.
