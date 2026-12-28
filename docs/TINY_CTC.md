# Conformer training and evaluation

## CPU training check

Training runs separately from the application. Install the speech
requirements in a training environment and add CPU PyTorch. The local check
used Python 3.13 and PyTorch 2.16.0+cpu.

```sh
python -m pip install -r speech_engine/requirements.txt
python -m pip install torch==2.16.0 --index-url https://download.pytorch.org/whl/cpu
python -m speech_engine.training asr_artifacts/tones.pt --steps 100
python -m speech_engine.training asr_artifacts/tones.pt --resume --steps 10
python -m unittest discover -s speech_engine -t .
```

The default batch uses two generated tone sequences in opposite orders,
with arbitrary character labels. Exact matches check CTC wiring only.

## GPU training

Use a CUDA-enabled PyTorch installation on a GPU host. Keep the GPU
runtime's PyTorch build when following the notebook instructions. The CPU
installation above is for local checks. The trainer uses the
`torch.amp.GradScaler` API.

| Model preset | Width | Blocks | Residual dropout |
| --- | ---: | ---: | ---: |
| tiny (default) | 64 | 2 | 0 |
| small | 128 | 6 | 0.1 |
| medium | 256 | 8 | 0.1 |

```sh
python -m speech_engine.training asr_artifacts/gpu-check.pt --device cuda --preset tiny --epochs 8
python -m speech_engine.training asr_artifacts/small.pt --labels asr_artifacts/pilot/labels.jsonl --device auto --preset small --dropout 0.1 --epochs 5 --batch-size 4 --augment --save-every 100
python -m speech_engine.training asr_artifacts/small.pt --labels asr_artifacts/pilot/labels.jsonl --resume --epochs 2 --batch-size 4 --save-every 100
```

`--device auto` selects CUDA when available and CPU otherwise. Use
`--device cuda` to fail early when a GPU is missing. CUDA defaults to FP16
autocast and gradient scaling with float32 CTC. Use `--no-amp` for full
precision. CPU training uses float32. Each report includes the device,
precision flag, parameter count, successful optimizer steps and skipped
updates. CUDA reports peak allocated and reserved memory in MiB per epoch.
If the first batch runs out of memory, start a fresh run with a smaller
batch or preset. Dropout is inactive during evaluation and live decoding.

### Recovery

Epoch mode saves the latest checkpoint after each epoch. `--save-every N`
also saves after every N minibatches. In a partial checkpoint, `epoch` counts
finished epochs and `batch_offset` counts batches in the next epoch.
Resuming with `--epochs 2` finishes a partial epoch and runs one more, or
runs two complete epochs from an epoch boundary. The trainer reproduces
the input order and skips optimizer updates for already consumed batches.
It still reads those files to reproduce augmentation. Dropout uses a seed
derived from the epoch and batch position. Use the same labels, batch size
and augmentation setting. The model configuration, optimizer, decay horizon
and AMP scaler state travel with the checkpoint. Hardware or precision
changes may affect numerical results. Existing checkpoints without model
metadata load as the original tiny model.

### Kaggle and Colab

1. Run `python -m scripts.package_training` from the repo root. The resulting
   `asr_artifacts/speech-engine.zip` includes the engine source and configuration.
   It excludes credentials, checkpoints and audio.
2. Open the [Kaggle notebook](../notebooks/kaggle_training.ipynb) or
   [Colab notebook](../notebooks/colab_training.ipynb). Supply the ZIP as
   described in the first cell. Choose a GPU runtime and run all cells.
   Check the printed device and successful step count before using speech.
3. To use private speech data, set `LABELS` to a reviewed JSONL path with
   its relative audio files intact. Only use data cleared for that runtime.
   Set a fresh run name for each experiment. The notebooks use a total epoch
   target and subtract completed epochs on restart.
4. Keep a private copy of both checkpoint files. Use the optional Drive
   setting on Colab or save Kaggle outputs and attach them as input to the
   next session. Set `RESTORE` to the saved directory when needed. Checkpoints
   on a discarded runtime disk cannot be recovered. No automatic external
   publication or storage connection is configured.

## Train on reviewed speech

Start with a fresh checkpoint and [reviewed recordings](DATASET.md).
The second command adds two more epochs.

```sh
python -m speech_engine.training asr_artifacts/tiny.pt --labels asr_artifacts/pilot/labels.jsonl --epochs 5 --batch-size 4
python -m speech_engine.training asr_artifacts/tiny.pt --labels asr_artifacts/pilot/labels.jsonl --epochs 2 --batch-size 4 --resume
```

All labels pass through the dataset validator. Only training examples
contribute characters, feature means, standard deviations and gradients.
The trainer scans training clips once for frame statistics and the data
fingerprint, then reads features on demand. Keep each clip at or below
20 seconds. Each epoch shuffles the training rows, pads each batch to its
longest clip and updates weights once per batch, including a short final
batch. CTC uses each clip's actual subsampled length. Reduce the batch size
from its default of four if memory runs low.

Each epoch replaces the latest checkpoint and prints a JSON line with cumulative
epoch and optimizer step counts, mean training loss and per-language
validation CER and WER as fractions. Validation uses full masked inference
and is omitted when there are no validation clips. Resume uses the same
batch size and continues the shuffle sequence from the last saved epoch.

With validation data, epoch mode also saves `tiny.best.pt` beside `tiny.pt`.
It ranks checkpoints by total word edits divided by total reference words
across languages, breaking ties with pooled CER. Exact ties keep the earlier
epoch. The logged `best_cer` belongs to the selected epoch. Keep both files
together and resume from `tiny.pt` with the original validation split.
Older runs start tracking best scores at the first resumed evaluation.

The default learning rate remains 0.002. For cosine decay add
`--decay-steps 740` to reach 0.0002 after 740 optimizer updates and
hold there. The log reports the last update's rate. Resume restores the
horizon and update count. With 294 clips and batches of four, each epoch
has 74 updates including the short final batch.

### Training-only augmentation

Use a fresh output path for an augmented run on the existing pilot.

```sh
python -m speech_engine.training asr_artifacts/iv-hi-pilot/augmented.pt --labels asr_artifacts/iv-hi-pilot/labels.jsonl --epochs 10 --batch-size 4 --augment
```

Each training clip gets a random 0.9×, 1.0× or 1.1× playback speed.
A windowed sinc filter limits aliasing during resampling. The trainer uses
the original speed if the result would exceed 20 seconds or leave too few
CTC steps for the target and its repeated characters. After normalization,
SpecAugment masks up to eight Mel bins and up to 10% of the frames (maximum
40 frames) before padding. The original audio, normalization statistics,
training fingerprint and validation inputs stay unchanged.

Augmentation defaults off. Resume inherits the saved setting and rejects a
conflicting flag. A separate epoch-seeded generator preserves shuffle order
and makes the transforms repeatable across resume. In a two-epoch smoke test
on 294 clips the loss fell from 4.83 to 3.61. All 44 validation predictions
were empty at epoch two. A longer controlled comparison is still needed.

### Local live transcription

Use a trusted local bundle. Install CPU PyTorch in the Django environment
as shown above, then set `ASR_CHECKPOINT=asr_artifacts/mixed/recognizer.pt`
in the project `.env` and restart Django. Paths are relative to the project
root unless absolute. The default Docker image excludes PyTorch and weights.
The browser sends PCM to Django. No external recognition service is used.

To use the ten-hour Hindi model, set
`ASR_HINDI_CHECKPOINT=asr_artifacts/recognizer-epoch-8.pt` in the same
file and restart Django. Only **Hindi only** uses this override. Leave it
empty to use the mixed bundle for every language. If the override points to
an unreadable file, Hindi sessions report an unavailable model.
See the [local comparison](../README.md#local-hindi-only-replay) for both
bundles on the same 44 clips. The results below describe the mixed bundle.

To rebuild this diagnostic on Windows, start with the [Hindi pilot](DATASET.md#expanded-hindi-training-pilot)
and its original ten-epoch checkpoint. Use fresh output paths. The first
command needs the local David and Zira desktop voices in Windows PowerShell.

```powershell
./scripts/synthetic_english.ps1 -Output asr_artifacts/local-prompts
python -m scripts.mixed_pilot asr_artifacts/iv-hi-pilot/labels.jsonl asr_artifacts/local-prompts asr_artifacts/mixed
python -m speech_engine.training asr_artifacts/mixed/live.pt --labels asr_artifacts/mixed/labels.jsonl --initialize asr_artifacts/iv-hi-pilot/tiny.pt --epochs 10 --batch-size 4 --decay-steps 1090
python -m scripts.export_local asr_artifacts/mixed/live.pt asr_artifacts/mixed/labels.jsonl asr_artifacts/mixed/recognizer.pt
```

Initialization reuses the custom encoder and remaps shared CTC labels by
character. The new run refits normalization, resets optimizer state and
trains on 294 Hindi clips, 96 synthesized English prompts and 45 joins
of Hindi and English training clips. The export uses the final checkpoint,
fits up to five characters of context from training labels and replays
validation through the live decoder. The training log ranks checkpoints
using greedy decoding. Exported bundles use prefix beam search instead.

| Live replay setting | Validation clips | CER | WER |
| --- | ---: | ---: | ---: |
| Both scripts, natural Hindi | 44 | 62.52% | 92.26% |
| Hindi only, same clips | 44 | 62.54% | 92.26% |
| Both scripts, synthetic English | 12 | 57.81% | 93.33% |
| English only, same clips | 12 | 55.48% | 88.33% |
| Both scripts, joined Hindi and English | 12 | 56.77% | 91.67% |

No validation transcript matched exactly. The English check holds out a
synthetic voice and combinations of familiar phrases. The joined examples
reuse validation audio fragments, with different voices for each language.
They test script transitions only. Natural English and spontaneous Hinglish
accuracy remain unknown. The 600 ms quiet threshold and 20 second segment
cap can split speech. Test these with actual microphones before deployment.

### Four-speaker learning diagnostic

Run this on the [expanded Hindi pilot](DATASET.md#expanded-hindi-training-pilot).
Use a fresh output name. The script writes a matching subset JSONL beside
the original labels and saves logs and checkpoints in the output directory.

```sh
python -m scripts.ctc_diagnostic asr_artifacts/iv-hi-pilot/labels.jsonl asr_artifacts/iv-hi-pilot/diagnostic
python -m speech_engine.evaluation asr_artifacts/iv-hi-pilot/diagnostic/cosine.best.pt --labels asr_artifacts/iv-hi-pilot/diagnostic.jsonl --verify-cache
```

The script takes the first four distinct speakers in each split with a
5–9 second recording, one clip per speaker. Both runs initialize with seed
42 and use 300 updates on the same batch of four. One keeps the rate
constant and the other uses a 300-update cosine schedule. Compare training
and held-out scores at the same final update. Selecting a checkpoint on four
validation clips gives a noisy estimate of performance.

The original `--steps` mode (default 100 steps) accumulates gradients across
all training clips before each update and saves once at the end. It reports
training exact matches. Keep existing step-based checkpoints in this mode.

Use only trusted local checkpoints. Resume requires the same
training features and labels in the same order. Checkpoints include the model,
optimizer, vocabulary and per-bin normalization. The tiny encoder uses two width-64
blocks, causal 4× subsampling and masked attention. Training processes full
clips with a dense mask. Keep recordings and checkpoints under the ignored
artifacts folder.

## Diagnose blank predictions on Hindi speech

Upload [colab_real_speech.ipynb](../notebooks/colab_real_speech.ipynb) to a
fresh GPU runtime. Set the Colab secret `HF_TOKEN` to a read token with
IndicVoices access, enable notebook access and run all cells. The default
Drive directory is `MyDrive/local-asr-checkpoints/real-hi-v2`. The notebook
streams the pilot into temporary runtime storage. Leave English disabled
for this experiment.

The first stage uses one short clip from each of four training speakers,
full precision, no augmentation, an initial blank bias of -2 and 20 warmup
updates. Every 50 updates it saves progress and scores both the familiar
clips and separate validation speakers. A low blank fraction alone can
also mean repeated or incorrect characters. Check CER, WER, empty outputs
and exact matches together.

After 300 updates the four familiar clips must have no empty transcripts
and pooled CER at most 10% to initialize the ten-epoch pilot. The pilot
fits normalization and vocabulary again on all training clips and aligns
head weights by character. Validation clips never enter the optimizer.
The trainer keeps the latest state even if no epoch beats 100% CER.
The notebook requires both validation CER and WER below 100% for export.
That minimum check alone cannot establish usability. Compare live decoder
replay on held-out speakers before considering a model change.

## Score a checkpoint

```sh
python -m speech_engine.evaluation asr_artifacts/tones.pt
python -m speech_engine.evaluation asr_artifacts/tiny.pt --labels asr_artifacts/pilot/labels.jsonl
```

The first command measures generated training tones only. For reviewed speech,
use a single labels file with the original training rows in order and separate
validation speakers. The evaluator checks the training fingerprint, uses the
saved normalization statistics and resets the streaming decoder for every clip.
It scores validation by default. Add `--split train` to measure memorization.
The final test split stays out of these experiments.

Each language group reports exact matches and total edit counts divided by
total reference units. CER counts Unicode code points including spaces after
NFC and whitespace normalization. WER counts whitespace-separated words.
Case and punctuation matter. Invalid UTF-8 predictions become replacement
characters. Error rates are fractions and can exceed one due to insertions.

## Verify cached inference

Run the comparison on the [Hindi pilot](DATASET.md#common-voice-hindi-28-pilot)
before expanding the training set.

```sh
python -m speech_engine.evaluation asr_artifacts/cv-hi-trim/tiny.pt --labels asr_artifacts/cv-hi-trim/labels.jsonl --verify-cache
python -m speech_engine.evaluation asr_artifacts/cv-hi-trim/tiny.pt --labels asr_artifacts/cv-hi-trim/labels.jsonl --verify-cache --split train
```

Each clip uses the same normalized features for cached streaming and a
full forward pass with the training attention mask. The check includes
the final flush. It fails on different output shapes, nonfinite logits,
logits outside absolute and relative tolerances of 1e-5, or any difference
in greedy CTC token IDs. The default evaluation skips the full pass.

At 300 steps, both paths returned identical token IDs for all four training
clips and both validation clips. Maximum absolute logit differences were
3.82e-6 or less on training and 2.87e-6 or less on validation. Both paths
missed both unseen transcripts (89.29% CER, 100% WER).

## Replay through the cached encoder

Load the weights into a `TinyCTC` in evaluation mode. Create a separate
`EncoderStream` and `GreedyStream` from `speech_engine.streaming` per
recording. Pass normalized frames shaped `[time, 80]` to the encoder with
`(features - mean) / std` using the checkpoint statistics. Send every
returned logits tensor to the greedy decoder. Set `final=True` on the
last encoder call, including an empty tail, to flush pending frames.
Accumulate token IDs and decode them with the checkpoint vocabulary.
The local Django adapter uses the same streaming encoder with one decoder per socket.

The encoder processes 16 input frames per chunk and retains up to 16
attention steps and six convolution steps per block. A local one-thread
CPU check used 1,000 generated frames, 16-frame updates, one warm-up and
five timed runs with the 110-step tone checkpoint. Median time for all
updates fell from 485.2 ms with repeated prefix inference to 105.6 ms with
caching. The largest absolute logit difference was 0.00000287 or less.
These timings exclude audio processing, networking and UI rendering.
