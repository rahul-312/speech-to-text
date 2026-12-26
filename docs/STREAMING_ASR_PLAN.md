# Train a streaming Hindi–English recognizer from scratch

The first end-to-end demo is a recorded sentence played at microphone speed through the actual recognition pipeline. For example, someone says “कल की meeting को Friday पर shift कर दो”. The screen shows revisable partial text, saves each stable segment once, and flushes the last words on Stop. No hosted calls, pretrained weights, LLM cleanup or second transcription pass.

## Build one model family

Use PyTorch with random initialization. Train the tokenizer only on training transcripts. Use tested tensor operations and loss functions. Own the feature pipeline, encoder, decoder logic, training loop and session state.

1. Accept the app's mono 16 kHz signed PCM in 100 ms messages. Carry unfinished frames across messages. Compute 80 log-Mel bins from 25 ms windows every 10 ms, without centered padding. Normalize using frozen training statistics.
2. Use causal 4× subsampling, causal convolution and chunk-limited attention in a Conformer. Start with 160 ms chunks and bounded left context. Train with the same attention boundaries as inference. Cache attention keys, values and convolution history per recording. Never require future chunks.
3. Start with a CTC output head to debug alignment. Add an RNN-T predictor and joint network to the same encoder, train jointly and compare both decoders on the same held-out recordings. Keep the simpler decoder if it wins on latency and accuracy.
4. Decode incrementally. Use silence to decide when to commit text. Preserve quiet speech around boundaries. Reset state between sessions. Treat punctuation and rewriting as separate later experiments.

Research reference: [Stateful Conformer with Cache-based Inference for Streaming Automatic Speech Recognition](https://research.nvidia.com/labs/conv-ai/publications/2024/2024-cacheaware-streaming/).

## End-to-end implementation plan

Keep the engine in a standalone speech_engine package with separate audio, data, models, training, decoding, streaming, inference and evaluation modules. Keep datasets, checkpoints and run logs outside Git and the application Docker image. Version the configuration, code, manifest and tokenizer together so each result can be reproduced.

| Milestone | Deliverable | Evidence required before scaling |
|---|---|---|
| 1. Audio replay | Independent speech_engine package, WAV replay command and timing logs | Streaming features match an offline causal reference for arbitrary input splits, silence and short tails. No dropped samples. |
| 2. Data | Versioned manifest, text conventions, speaker splits and tokenizer | Audit short sentences across [supported languages and mixed scripts](DATASET.md). Check audio against labels, duplicate files and speaker leakage. |
| 3. Learning | Small configuration of the streaming encoder, CTC loss, greedy decoder, checkpoint and resume | Memorize a tiny training batch with near-zero character error. Verify that changing future audio cannot change earlier encoder outputs. This tests wiring only. |
| 4. Generalization | Train on progressively larger licensed speech sets | Report errors on unseen speakers separately for each language group. Compare cached inference with chunk-masked training evaluation. Investigate discrepancies before increasing model size. |
| 5. Streaming comparison | Joint CTC and RNN-T training, endpoint detection and transcript stability tests | Replay identical audio through both decoders. Compare word errors, revisions, latency, memory and time spent training. |
| 6. Application | Connect the chosen decoder to Django Channels behind an explicit engine setting | Exercise real microphones, Stop, disconnects, concurrent sessions and history edits. Verify that decoding works without hosted inference or text correction. |
| 7. Deployment | Package the selected weights, tokenizer, normalization statistics and decoder settings as one versioned release | Compare PyTorch and ONNX outputs, including cached state. Accept quantization only after measuring accuracy, memory and latency. Test a clean install without API credentials or internet access. |
| 8. Operations | Load test the inference worker, monitor failures and retain a known-good release | Simulate overload and worker failure, restore a checkpoint and roll back a model release. Repeat the fixed evaluation suite for every candidate. |

## Progress on December 26, 2026

| Milestone | Evidence so far | Remaining work |
| --- | --- | --- |
| 1. Audio replay | Microphone and WAV paths share the feature extractor. The [latest benchmark](../README.md#latest-extractor-benchmark) covers up to nine minutes. | Measure end-to-end text latency once recognition is connected. |
| 2. Data | The [expanded Hindi pilot](DATASET.md#expanded-hindi-training-pilot) has 35 min 27 s from 67 training speakers and 14 separate validation speakers. | Listen to the automatically screened labels and document corrections. |
| 3. Learning | Ten epochs on 294 clips yielded 75.90% training CER. Both [diagnostic runs](../README.md#learning-rate-comparison) reached under 1% training CER on four longer clips after 300 updates. | Measure training error over more epochs on the full pilot. |
| 4. Generalization | Both selected diagnostic checkpoints had 100% WER on four held-out speakers. The trainer now saves the lowest validation WER with CER as a tiebreaker. | Compare schedules on all 44 local validation recordings. Keep official evaluation data reserved. |
| 5–8. Decoder comparison through operations | The app provides audio preview and manual history. The research decoder runs separately. | Compare decoders, integrate recognition, package weights and test worker capacity and recovery. |

## Data decisions

Record consent and permitted uses for each source. Store path, duration, speaker ID, source, split, language mix, verbatim text and normalized text. Preserve the original transcript. Agree on names, loanwords, numbers and acronyms before labeling. Use the native scripts in the dataset guide, including Kannada and Telugu, and Latin for English. Include switches within sentences and test technical terms such as Django and PostgreSQL. Keep validation and final test speakers separate from training and from each other. Freeze the test set before tuning.

Plan for 4,000 unique hours of usable speech across the corpus. Count each clip once even if it is both noisy and bilingual. Evaluate LibriSpeech, Common Voice and AI4Bharat collections for coverage and permitted use. Fill gaps with consented recordings of spontaneous conversations. Audit label quality and speaker diversity before expanding each source. Track rejected audio separately.

## Training and evaluation

- Convert accepted recordings to mono 16 kHz PCM, validate duration against the transcript and group clips into shards. Derive normalization statistics from the training split only. Confirm the multilingual tokenizer can encode and reconstruct every supported script.
- Sample batches by audio length, balance language groups, and apply noise, reverberation and spectrogram masking during training. Keep evaluation audio unchanged.
- Record seeds, training configuration, loss curves, throughput and peak memory. Save model, optimizer, scheduler, random state and sampling position. Verify resumed training on a controlled batch.
- Choose checkpoints on validation results. Compare with and without vocabulary boosting for names and technical terms. Evaluate punctuation, numbers and word timestamps separately from verbatim recognition. Use the frozen test set for release evaluation.

## Free cloud setup

Follow the [free cloud training and deployment plan](FREE_CLOUD_SETUP.md) by default. Stream licensed datasets from their hosts, use temporary GPU sessions and keep resumable checkpoints in private storage. The full-copy estimates below apply only if we choose to maintain our own copy of the corpus.

## Optional full-copy storage budget for 4,000 hours

Use **2 TB of working storage plus an independent backup** for a full local copy with on-demand features. These estimates use decimal GB and TB. Corpus hours measure recorded audio. Actual source formats, discarded clips and retention policies can change the totals.

| Working data | Budget | Basis |
|---|---:|---|
| Accepted training, validation and test audio | 460.8 GB | 4,000 × 3,600 seconds × 16,000 samples × 2 bytes |
| Original downloads | 460.8 GB | Allow one more PCM-equivalent copy. Measure actual archives before bulk download. |
| Extraction, resampling and temporary files | 150 GB | Process in bounded batches and remove reproducible scratch files after verification. |
| Checkpoints, exports and experiment logs | 100 GB | Retain selected runs and resumable checkpoints within this cap. |
| Environments, manifests, evaluation and tools | 50 GB | Planning allowance |
| **Working total** | **1,221.6 GB** | **About 1.53 TB capacity with 20% kept free** |

Compute features and augmentations as audio is loaded. Caching every 80-bin float32 frame at 100 frames per second adds 460.8 GB. That raises the capacity target to about 2.10 TB with the same free-space margin. Choose 4 TB if retaining that cache, multiple corpus versions or larger original recordings.

Reserve a separate 1 TB backup for one copy of the assumed source archives, labels, manifests, code and selected checkpoints. Rebuild derived PCM from the originals. Increase backup capacity if originals exceed the allowance or if keeping multiple versions. Verify a sample restore. Keep backups separate from the working drive.

For a self-managed remote copy, place the working set and backup on remote storage. Running the released recognizer only requires its model bundle and runtime. Size user history and any explicitly retained audio separately.

## Compute and cost

Use the laptop for feature tests, small training batches and CPU replay. Start with 2 layers and width 64 for tests. Try 12 layers and width 256 on a GPU after measuring memory. Keep the same streaming code across configurations.

Raw 16 kHz mono PCM takes 115.2 MB per hour. Keep bulk data and checkpoints off the laptop's nearly full system drive. Measure a representative training run including validation and checkpoint writes. Estimate GPU hours as corpus hours × epochs ÷ audio hours processed per wall hour. Compare with available free compute before scaling.

## Release checks

- Measure word and character error by language group, wrong-script words, missed final words and duplicates. Report clean and noisy speech separately.
- Time speech onset to first visible text and last spoken sound to final commit at the browser. Report median and 95th percentile. Initial goals are median under 500 ms for each and sustained processing faster than playback on the target CPU.
- Replay long sessions to check bounded memory and queue depth. Include pauses, mid-word chunk boundaries and Stop during speech.
- Preserve the existing passcode, WebSocket events, final segment persistence and CRUD behavior. Run inference away from the Channels event loop. Keep the existing app working during research.
- Load weights once per worker, isolate session caches and cap active sessions based on load tests. Drain pending audio on Stop and preserve finalized text on disconnect. Track queue depth, memory, latency and error counts without logging audio or transcripts. Keep training data collection opt-in.
