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
For a small set of [reviewed recordings](DATASET.md), use a fresh checkpoint.

```sh
python -m speech_engine.training asr_artifacts/tiny.pt --labels asr_artifacts/pilot/labels.jsonl
```

All labels pass through the dataset validator. Only training examples
contribute characters, feature means, standard deviations and gradients.
The CPU experiment holds up to 120 seconds of training features in memory,
with at most 20 seconds per training clip. Each optimizer step traverses
the complete batch one utterance at a time. The exact count measures
memorization on that batch. Use separate speakers to measure generalization
in a later experiment.

Use only trusted local checkpoints. Resume adds steps and requires the same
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
