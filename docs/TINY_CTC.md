# CPU training check

The small Conformer runs separately from the application. Install the speech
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
optimizer, vocabulary and per-bin normalization. The encoder uses two width-64
blocks, causal 4× subsampling and masked attention. Training processes full
clips with a dense mask. Keep recordings and checkpoints under the ignored
artifacts folder.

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
These experimental modules run separately from Django.

The encoder processes 16 input frames per chunk and retains up to 16
attention steps and six convolution steps per block. A local one-thread
CPU check used 1,000 generated frames, 16-frame updates, one warm-up and
five timed runs with the 110-step tone checkpoint. Median time for all
updates fell from 485.2 ms with repeated prefix inference to 105.6 ms with
caching. The largest absolute logit difference was 0.00000287 or less.
These timings exclude audio processing, networking and UI rendering.
