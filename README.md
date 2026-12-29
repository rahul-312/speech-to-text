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

**Hindi training status · 28 December 2026.** The ten-hour V4 checkpoint
scored **45.34% character error and 72.24% word error** on 267 held-out clips.
To try it locally, put the downloaded bundle in `asr_artifacts/`, set
`ASR_HINDI_CHECKPOINT=asr_artifacts/recognizer-epoch-8.pt` in `.env`,
restart Django and choose **Hindi only**. English and Hinglish continue
using `ASR_CHECKPOINT`. Clear the override to use that model for Hindi too.
See [experiment results](#hindi-training-results) and
[continue from two hours to ten](#continue-from-two-hours-to-ten).

For general GPU experiments, see [training on CUDA](docs/TINY_CTC.md#gpu-training).
The generic [Kaggle](notebooks/kaggle_training.ipynb) and
[Colab](notebooks/colab_training.ipynb) notebooks use the source-only ZIP
from `python -m scripts.package_training`. The Hindi notebooks bundle their own source.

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

## Model evaluation

After applying migrations, sign in and open **Evaluate** (`/evaluate`). Choose
Hindi, English or Hinglish. Record a short sentence or replay a WAV, enter the
exact words you spoke, then click **Save and score**. The transcript goes to
History. Scoring saves the reference under your account. Audio stays out of
the database. **Evaluate original** in History also works for completed live
transcriptions made since this feature was installed.

- Wrong words show expected → recognized, missing words are struck through
  and extra words are underlined. Editing History leaves the original score
  intact. Deleting a segment invalidates the evaluation. Deleting the
  transcription removes it entirely.
- Word and character error rates divide the minimum number of edits by
  reference words and Unicode code points respectively. Lower is better.
  Insertions can push rates above 100%. As in training, scoring normalizes
  Unicode to NFC and collapses whitespace. Case, punctuation and spaces
  between words count for character scoring. Each text is limited to 300
  words and 1,500 characters.
- Finalization measures server time from Stop or the recording limit to
  final transcript processing. It excludes network delivery and browser rendering.
- The dashboard pools edit counts across all scored clips per checkpoint
  (filename stem and short SHA-256 digest) and language setting. It averages
  available finalization times. Use identical WAVs and references across
  checkpoints to compare versions. These personal scores are separate from
  the 267-clip validation benchmark.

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

### Hindi training results

The goal is to recognize speech from people absent from training. The
[IndicVoices importer](scripts/indicvoices_corpus.py) streams a pinned Hindi
training split, reserves speakers by ID, limits each speaker to ten clips,
and filters duplicate audio and cross-split transcripts. It converts audio
to 16 kHz mono PCM16. Automatic checks cover audio integrity and whether the
transcript can fit the available CTC frames. Listening review is still needed
to verify the words. The official validation split remains unused.

**How to read the results.** An epoch is one pass over the training set.
CER and WER count substitutions, deletions and insertions divided by the
reference character or word count. Lower is better. Insertions can push
either rate above 100%. Exact means the whole normalized transcript matched.
Greedy decoding chooses the highest-scoring token per frame and collapses
repeats and blanks. Live replay uses the app's streaming decoder, including
endpoint detection, beam search and a character model fitted on training text.
The two decoders can give different results for the same weights.

#### V4 results on the same 267 recordings

Each row uses live replay on about 30 minutes of held-out Hindi speech
containing 19,807 reference characters and 4,398 words. The first four checkpoints
scored **0/267 exact transcripts**. Epoch 8 of the ten-hour run scored **3/267**.
The same validation set has informed
development decisions, so these scores are development results.

| Training stage | Clips | Speakers | Character edits | CER | Word edits | WER | Empty |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 32 clips | 32 | 32 | 15,326 | 77.38% | 4,619 | 105.03% | 0 |
| 128 clips | 128 | 128 | 14,865 | 75.05% | 4,477 | 101.80% | 0 |
| 30 minutes | 243 | 243 | 14,662 | 74.02% | 4,325 | 98.34% | 0 |
| **2 hours, epoch 10** | **1,014** | **783** | **12,231** | **61.75%** | **4,176** | **94.95%** | **1** |
| **10 hours, epoch 8** | **5,457** | — | **8,980** | **45.34%** | **3,177** | **72.24%** | **0** |

The continuation selected two-hour epoch 10 and stopped at epoch 13 after
five epochs without improving live WER. Epoch 13 had lower CER (40.97%)
but slightly higher WER (72.37%). The exported bundle uses epoch 8.
Compared with two hours, the ten-hour model made **999 fewer word errors**
and **3,251 fewer character errors** on the same 267 clips. Word recognition
remains unreliable.

#### Local Hindi-only replay

Both bundles used the app's **Hindi only** decoder on the same 44 validation
clips from 14 speakers, with 4,002 reference characters and 878 words.

| Bundle | Character edits | CER | Word edits | WER | Exact | Empty |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Mixed model | 2,503 | 62.54% | 810 | 92.26% | 0/44 | 0 |
| Hindi V4, epoch 8 | 1,658 | 41.43% | 584 | 66.51% | 0/44 | 0 |

The Hindi override reduced word errors by 226. These clips may overlap the
267-clip set. Neither comparison establishes English, Hinglish or live
microphone accuracy.

**Why V4 paused.** The two-hour run finished all ten epochs. Training loss
fell from 3.3394 to 1.7862. Its final greedy scores were as follows.

| Group | Clips | CER | WER | Frames with blank ranked first | Mean blank probability |
| --- | ---: | ---: | ---: | ---: | ---: |
| Original warmup clips | 4 | 55.06% | 90.74% | 57.40% | 52.92% |
| Current training sample | 32 | 54.39% | 98.87% | 64.30% | 56.37% |
| Fixed development sample | 16 | 60.06% | 96.98% | 61.34% | 52.21% |

The [stage selection code](scripts/hindi_v4.py) requires at most 50% CER
on **both training groups**. Neither passed. The notebook paused before
the 10-hour stage. We ran full live replay separately to obtain the final
row above. Changing only `MAX_STAGE` to `"10h"` will still hit this check.
On the 16-clip sample, epoch 7 had the lowest WER (95.46%) and epoch 10
had the lowest CER (60.06%). Full live comparison selected epoch 10.

#### What changed from V1 to V4

The Colab T4 smoke test learned both generated tones in 97 successful
updates. Real speech proved considerably harder. V1 and V2 used 264 Hindi
training clips from 49 speakers (30.15 minutes) and 16 validation clips
from five other speakers (3.02 minutes). Their live scores are comparable
within this table. V3 and V4 used the larger 267-clip validation set.

| Pilot | Checkpoint | Live CER | Live WER | Exact |
| --- | --- | ---: | ---: | ---: |
| V1 | Epoch 1, selected | 94.93% | 98.27% | 0/16 |
| V1 | Epoch 10, replayed separately | 93.87% | 97.84% | 0/16 |
| V2 | Epoch 7, selected | 76.57% | 96.98% | 0/16 |
| V2 | Epoch 10, replayed separately | 74.31% | 94.38% | 0/16 |

- **V1** trained the small Conformer for ten epochs. Loss fell from 5.4254
  to 3.6107, yet greedy decoding returned empty text on every validation
  clip throughout training. Blank was the top token on every measured frame
  in the final training and validation samples.
- **[V2](notebooks/colab_real_speech.ipynb)** used the tiny model, full
  precision, no augmentation, a lower initial blank bias and learning-rate
  warmup. It first learned four clips, then expanded to the pilot. The live
  decoder favored epoch 10 over the greedy selector's epoch 7.
- **[V3](notebooks/colab_hindi_v3.ipynb)** completed the ten-hour import
  in Colab and trained the small Conformer. Epochs 1–2 used clean audio,
  3–5 added feature masking, and 6 onward also varied playback speed.
  Greedy blank frames reached 100% before augmentation began. Live WER
  selected epoch 5 (99.55% WER, 96.34% CER). After five epochs without
  improvement, training stopped at epoch 10 (100.05% WER, 97.08% CER,
  99.41% greedy blank frames, no exact matches).
- **[V4](notebooks/colab_hindi_v4.ipynb)** reused V3's four-clip checkpoint
  and expanded through nested, speaker-diverse training sets. It disabled
  dropout and augmentation to isolate learning rate and normalization.
  Three 32-clip runs compared peak rates of 0.002 and 0.0005 with fresh
  statistics, plus 0.0005 with retained statistics. The selected run used
  **0.0005 and fresh statistics**. Later stages inherited those settings.

#### V4 controls and local checks

In a separate CPU experiment with the tiny model, expanding the vocabulary
left CER on four familiar clips at 0.38%. Recomputing feature normalization
raised it to 53.46% before any weight updates. In the shortened 32-clip
comparison, the original rate triggered the collapse detector. At the lower
rate, retaining the old statistics improved recall of the original four
clips but worsened CER on the 32-clip group (87.56% versus 78.92% with fresh
statistics). This explains why V4 measures both groups. The CPU experiment
does not establish a single cause for V3's failure.

V4 tracks mean blank probability separately from how often blank ranks
first. A trial stops after three consecutive epochs with at least 99%
blank-first frames and at least 95% CER on the current training sample.
The separate 50% progression check applies at stage completion. Eligible
final checkpoints are ranked by development CER, then WER. Full live replay
is reported separately. The notebook also shows reference and predicted
text and plays three clips with dense labels for listening review.

### Running V4 in Colab

1. Use the Google account containing `MyDrive/local-asr-checkpoints/real-hi-v3/four-clips.pt`.
   For a new setup, follow the [V3 setup guide](docs/FREE_CLOUD_SETUP.md#hindi-v3-on-colab)
   to create the warmup checkpoint. Keep the V3 files for comparison.
2. Upload [colab_hindi_v4.ipynb](notebooks/colab_hindi_v4.ipynb) in Colab
   and select a GPU runtime. The reported runs used a Tesla T4.
3. Enable notebook access to a Hugging Face read token named `HF_TOKEN`
   in Colab Secrets for [IndicVoices](https://huggingface.co/datasets/ai4bharat/IndicVoices).
   Choose **Run all** and approve Drive access if you trust the notebook.
   If Secrets times out, enter the token at the hidden dataset prompt and
   press Enter. Keep secrets out of cells, logs, screenshots and Git.
4. The notebook reuses `/content/asr-data/real-hi-v3` when available.
   A fresh runtime streams the corpus again to temporary Colab storage.
   The stage limit controls training, not the initial corpus download.
   Keep notebook outputs private because examples include audio and text.
5. Leave `MAX_STAGE = "128"` for the first run. After reviewing the results,
   set it to `"30m"` and then `"2h"` in successive runs. In a connected
   runtime, set the variable in a new cell and call `experiment()`.
   If the session disconnects, rerun the notebook with the same settings.

| Stage | Epoch budget | Current outcome |
| --- | ---: | --- |
| Four clips | 300 warmup updates in V3 | Reused as the V4 starting point |
| 32 clips | 40 per trial | One configuration selected |
| 128 clips | 25 | Passed |
| 30 minutes | 15 | Passed |
| 2 hours | 10 | Completed, progression paused |
| 10 hours | Up to 30 in the continuation notebook | Stopped at 13, exported epoch 8 |

V4 writes to `MyDrive/local-asr-checkpoints/real-hi-v4/`. Each trial folder
contains `settings.json`, `metrics.jsonl` and `latest.pt`. The trainer saves
every 100 batches and at epoch boundaries. When eligible, it also saves
`latest.best.pt` by greedy validation WER, with CER breaking ties.
Promoted stages cache full replay scores in `live.json`. The separate
two-hour replay below prints scores and discards its temporary bundle.

#### Continue from two hours to ten

Upload [colab_hindi_v4_10h.ipynb](notebooks/colab_hindi_v4_10h.ipynb) to
Colab, select a GPU, enable the read secret and choose **Run all**. Use
the same Drive account as V4. The notebook reads `latest.pt` from both
`30m-scale-0.25-retain-False` and `2h-scale-0.25-retain-False` under
`MyDrive/local-asr-checkpoints/real-hi-v4`. It also checks the two-hour
`latest.best.pt` when present. The V3 warmup checkpoint is unnecessary.

The [continuation code](scripts/hindi_v4_continue.py) scores the checkpoints
on identical validation recordings using the live decoder. Lower WER wins,
with CER breaking ties. Both rates must be below 100% and the two-hour
checkpoint must improve on the 30-minute baseline without a collapse stop.
The 50% training CER check still applies in the original staged experiment.

The ten-hour stage inherits the selected weights, learning-rate scale and
normalization policy. It starts a fresh optimizer with a warmup and cosine
decay. Dropout and augmentation remain off. It scores live validation each
epoch and stops after five epochs without improvement, three consecutive
near-blank training probes, or 30 epochs. A candidate bundle is written only
if the selected live score improves on the two-hour result.

All new files go under `real-hi-v4/10h-live-v1`. Rerun the notebook unchanged
to reuse completed comparison scores and recover training from the latest
100-batch or epoch checkpoint. A new runtime streams the corpus again. The
notebook leaves previous checkpoints and the app model unchanged.

#### Kaggle fallback for the selected two-hour checkpoint

Colab selected epoch 10 from `real-hi-v4/2h-scale-0.25-retain-False/latest.pt`.
If Colab cannot allocate CUDA, download that file from Drive and rename the
copy `hindi-2h.pt`. Import [kaggle_hindi_v4_10h.ipynb](notebooks/kaggle_hindi_v4_10h.ipynb)
into a private Kaggle notebook, attach the copy as a private input, enable
Internet and a GPU, and grant access to a read-only `HF_TOKEN` in Secrets.
The notebook checks CUDA before importing audio, verifies the training
fingerprint, and repeats live validation before starting the ten-hour run.

Save the entire `/kaggle/working/10h-live-v1` folder privately before ending
the session. A fresh session needs the original input plus that saved folder
as a second input to resume. Unsaved runtime files may be lost. Temporary
audio stays outside the output directory. Rebuild the notebook with
`python -m scripts.build_kaggle_v4`.

#### Reproduce the two-hour comparison

Run this in a **Colab code cell** after V4 has prepared the dataset and
defined `groups`, `validation` and `run`. It scores the saved checkpoints
on the same 267 clips without retraining or changing the app. The reported
two-hour result above comes from `latest.pt`.

```python
trial = run / "2h-scale-0.25-retain-False"
manifest = root / "v4-2h-evaluation.jsonl"
manifest.write_text(
    "".join(json.dumps(row) + "\n" for row in groups["2h"].rows + validation.rows),
    encoding="utf8",
)
for name in ("latest.best.pt", "latest.pt"):
    checkpoint = trial / name
    if checkpoint.exists():
        print(name, "epoch", load(checkpoint)["epoch"])
        with tempfile.TemporaryDirectory() as tmp:
            scores = export(checkpoint, manifest, Path(tmp) / "candidate.pt")
            print(json.dumps(scores, indent=2))
```

For changes to the bundled source, run `python -m scripts.build_colab_v4`
from the repository root to regenerate both V4 notebooks. See the
[V4 setup guide](docs/FREE_CLOUD_SETUP.md#hindi-v4-transition-experiment),
[training loop](speech_engine/training.py), [live decoder](speech_engine/live.py)
and [export script](scripts/export_local.py).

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
| GET | `/api/evaluations?page=1` | Paginated scores and all-page totals by checkpoint and language |
| GET, PATCH, DELETE | `/api/evaluations/{transcription_id}` | Inspect original prediction, set or replace score with `{"reference":"..."}`, or clear score and reference while keeping History |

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

The V4 speech engine check used the optional training and audio dependencies.
The default environment skips tests that require those libraries. Frontend
results below are from earlier checks.

| Check | Result |
| --- | --- |
| Speech engine | 58 passed with optional dependencies, 1 CUDA test skipped on CPU |
| Backend with SQLite | 72 passed with Hindi and mixed replay fixtures, 3 PostgreSQL-specific tests skipped |
| Frontend | 45 passed |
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

1. Compare the Hindi override with the mixed model on independent microphone
   recordings using known reference transcripts.
2. Review labels by ear, compare [training-only augmentation](docs/TINY_CTC.md#training-only-augmentation)
   against a clean baseline, and test independent speakers and physical
   microphones before replacing the app model.
3. Collect reviewed English and Hindi–English code-switched recordings.
   Use the [dataset guide](docs/DATASET.md) for speaker splits, manifests
   and tokenizer preparation. Report language-specific results separately.

See the [streaming ASR plan](docs/STREAMING_ASR_PLAN.md) and
[free cloud setup](docs/FREE_CLOUD_SETUP.md). Keep private audio under
`samples/` and datasets, checkpoints and run logs under `asr_artifacts/`.
Both directories are excluded from Git and the Docker build context.
