# Free cloud setup for streaming speech recognition

This is the default infrastructure plan for the [Hindi, English and Hinglish recognizer](STREAMING_ASR_PLAN.md). The spending target is ₹0. Train from random weights without pretrained models, an LLM or a transcription API. Microphone capture and WAV replay use the local feature extractor. Word recognition will follow model training.

The 4,000-hour target describes the amount of unique speech we want to use. Streaming lets us avoid buying a 2 TB drive. Free services cannot guarantee enough GPU time, bandwidth or persistent storage to finish training at that scale.

## Where each part runs

| Component | Service | What to keep there |
|---|---|---|
| Development | Laptop and GitHub | Source, tests, configurations and small synthetic fixtures |
| Training | [Kaggle](https://www.kaggle.com/page/GPU-tips-and-tricks) | GPU notebook, temporary audio batches and training process |
| Experiments | [Google Colab](https://research.google.com/colaboratory/faq.html) | Optional development and evaluation sessions |
| Audio | [Hugging Face dataset streaming](https://huggingface.co/docs/datasets/en/stream) | Read licensed source shards on demand |
| Persistent training state | [Private Hugging Face Hub repository](https://huggingface.co/docs/hub/storage-limits) | Checkpoints, tokenizer, manifests, metrics and model releases |
| Independent backup | [Google Drive](https://support.google.com/drive/answer/9312312/17196458) | Selected recovery checkpoint and release bundle within available space |
| Model demo | [Hugging Face Spaces](https://huggingface.co/docs/hub/spaces-overview) | CPU inference with a disposable local cache |
| Application demo | [Render](https://render.com/docs/free) and [Neon](https://neon.com/docs/introduction/plans) | Django Channels, React and PostgreSQL transcript history |

## Setup and training

1. Check the free quotas, available GPU, network access and remaining private storage in each account. Use free resources only. If a quota runs out, pause or reduce the experiment.
2. Keep credentials in notebook or deployment secrets. Separate dataset read access, checkpoint writes and deployment read access. Exclude recordings, tokens, weights and notebook outputs from Git.
3. Inspect [LibriSpeech](https://huggingface.co/datasets/openslr/librispeech_asr), [IndicVoices](https://huggingface.co/datasets/ai4bharat/IndicVoices) and the [Hinglish collection](https://huggingface.co/datasets/agarwalayushi/hinglish). Verify access, source licences, script quality, duplicates and genuine language switching. Reserve [CoSHE-500](https://huggingface.co/datasets/Trelis/CoSHE-500) for evaluation. Keep test speakers out of training.
4. Pin dataset revisions and record sample IDs, shard order, shuffle seed and splits. Test streaming from the notebook before launching training. Cache a bounded set of shards and generate features and augmentations in memory. Repeated passes still consume bandwidth.
5. Train the streaming Conformer with CTC, then add the RNN-T head as described in the main plan. Record GPU memory, audio hours processed per wall hour, network use and error rates for each language group.
6. Save model, optimizer, scheduler, random state, data iterator state, step, configuration and tokenizer together. Upload each checkpoint to private storage and verify it before retiring an older copy. Track storage used by repository history as well as visible files.
7. Start a fresh session, restore the checkpoint and verify the next sample IDs and training step. Repeat from the independent backup. Treat notebook disks as disposable.

## Storage controls

Start with an **80 GB private storage budget**. These are planning caps, subject to the actual account limit.

| Contents | Budget |
|---|---:|
| Resumable checkpoints | 30 GB |
| Experimental weights and releases | 20 GB |
| Consented custom speech and evaluation clips | 25 GB |
| Tokenizer, manifests, configurations and logs | 5 GB |

Keep source audio at its original host where possible. Only store custom recordings in approved private locations with consent covering cloud processing. A checkpoint backup cannot recover unique recordings. Confirm separate backup capacity before collecting irreplaceable data.

## Deployment and acceptance

- Export the chosen model to ONNX and compare it with PyTorch on identical recordings. Measure partial-text latency, finalization delay, peak RAM and sustained processing speed on the free CPU.
- Test the model independently in Spaces. For the integrated demo, first try running inference with Django on Render if memory permits. Otherwise benchmark a protected inference service in Spaces, including network delay. Keep database credentials and access tokens server-side.
- Verify Django login, cross-account isolation, shared recording capacity, partial and final transcripts, Stop, disconnect recovery and history CRUD. Confirm that the new engine makes zero Gemini calls and that audio stays out of application logs.
- Test cold starts and session interruptions. Free hosting can sleep. If neither deployment meets real-time requirements, run the demo locally and document the measured limits.
