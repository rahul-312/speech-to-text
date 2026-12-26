# Prepare multilingual recordings

## IndicVoices Hindi listening pilot

Review the access conditions on [AI4Bharat IndicVoices](https://huggingface.co/datasets/ai4bharat/IndicVoices).
After the account has access, use a read token with gated repository access
in `HF_TOKEN` in the environment or the ignored project `.env`. Keep tokens
out of notebooks, command arguments and logs. Install the optional packages
in a training environment with enough free disk space.

```sh
python -m pip install -r speech_engine/requirements.txt datasets soundfile python-dotenv
python -m scripts.stage_indicvoices asr_artifacts/indicvoices-hi
```

The script streams the pinned Hindi train split and examines up to 200 rows.
It saves up to 60 seconds of mono 16 kHz audio, with at most three clips
per speaker. Adjust with `--scan`, `--seconds` and `--per-speaker`. These
limits cover selected audio and rows. Parquet reads can transfer additional
data. Use a new output folder for each run.

Review `listen.html` alongside `review.jsonl`. Check verbatim labels,
script flags, audio quality and speaker coverage. The script hashes speaker
IDs, skips duplicate PCM and leaves consent unconfirmed. Resolve permissions
and review before preparing training labels. Keep the validation split
separate. Credit AI4Bharat IndicVoices under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)
and record the conversion to PCM16.

### First streaming run

The December 23 pilot used the default limits and the revision pinned in
[`stage_indicvoices.py`](../scripts/stage_indicvoices.py).

| Check | Result |
| --- | --- |
| Hindi training rows scanned | 200 |
| Saved for listening | 16 clips from 11 speaker IDs, 59.932 seconds |
| Feature extraction | 5,977 frames with 80 finite values each |
| Review files | 1,934,306 bytes including WAVs, manifest and listening page |
| Automated checks | 16 matching PCM hashes and page links, no duplicate PCM or script or full-scale flags |
| Training use | 0 clips pending listening and permission review |

Open `asr_artifacts/indicvoices-hi/listen.html` locally.

### Expanded Hindi training pilot

The December 26 experiment uses the same pinned AI4Bharat IndicVoices
Hindi training split. The [dataset card](https://huggingface.co/datasets/ai4bharat/IndicVoices)
lists CC BY 4.0. The [collection paper, section 4.4](https://arxiv.org/html/2403.01926v1)
documents participant consent. The importer records consent on that
source-level basis for this local experiment. Individual forms were not
inspected. Labels come from the corpus and received automated checks only.
Review the listening page before treating these as manually verified pairs.

Use a new directory, the staging dependencies above and [CPU PyTorch](TINY_CTC.md).
The importer checks the staging manifest against the SHA-256 of this
specific pilot before writing labels. A changed selection needs a separate
review of its provenance and permissions.

```sh
python -m scripts.stage_indicvoices asr_artifacts/iv-hi-pilot --seconds 2700 --scan 1500 --per-speaker 10
python -m scripts.indicvoices_pilot asr_artifacts/iv-hi-pilot
python -m speech_engine.training asr_artifacts/iv-hi-pilot/tiny.pt --labels asr_artifacts/iv-hi-pilot/labels.jsonl --epochs 10 --batch-size 4
python -m speech_engine.evaluation asr_artifacts/iv-hi-pilot/tiny.pt --labels asr_artifacts/iv-hi-pilot/labels.jsonl --verify-cache
```

Staging converted 452 clips to mono PCM16 at 16 kHz. The importer excluded
19 script flags, nine full-scale recordings and 86 clips outside the
1–20 second range or without sufficient CTC steps. It checked audio hashes
and assigned speaker hashes beginning with 0 or 1 to local validation.
The official validation split stays unused. The builder rejects duplicate
PCM and speaker overlap. The two groups also shared no normalized transcripts.

| Local split | Clips | Speakers | Duration |
| --- | ---: | ---: | ---: |
| Training | 294 | 67 | 35 min 27.019 s |
| Validation | 44 | 14 | 5 min 47.368 s |

The manifest SHA-256 is `7ae69c50cf949a5bfef5b21d5e719b9a8f8c6acab7eb49d7895488dccc7ef35a`.
Seven retained clips also appeared in the earlier listening sample.
Keep the original `review.jsonl`, audio and generated labels together with
the local `v1` manifest and tokenizer.

### Ten-hour Hindi corpus importer

The larger importer reads the pinned IndicVoices Hindi training split directly.
Use the same access and environment setup as the listening pilot. The command
below starts a network download. Run it only when storage is available.

```sh
python -m scripts.indicvoices_corpus asr_artifacts/iv-hi-10h
```

The defaults target **10 hours of retained training speech** plus **30 minutes
of validation speech**. Set `--train-seconds`, `--validation-seconds`,
`--per-speaker` (default 10 clips) and `--scan` (default 50,000 rows) for
smaller trials. Each split can exceed its target by one complete clip.
The preflight checks for 3.19 GiB free with these defaults, including a
2 GiB reserve. The importer checks again every 100 accepted clips.
Parquet transfers and the Hugging Face cache may require more space.

The source, consent evidence, PCM conversion, speaker hashing and alignment
screening match the expanded pilot. The importer drops duplicate PCM and
prevents normalized transcripts from crossing splits. It records source-level
consent for the pinned stream and uses automated checks only. The output
contains audio, labels, a summary and a versioned manifest and tokenizer.
The output directory appears only after both targets and validation succeed.
An interrupted run restarts from the beginning. To inspect labels by ear,
run `python -m scripts.listening_review asr_artifacts/iv-hi-10h/labels.jsonl`.

The full import is pending. An offline test replayed existing Hindi WAVs
through a simulated input stream and loaded 150 training and 23 validation
clips. The fixture reused pseudonyms as input IDs, so those test splits
are temporary and must not be combined with the pilot.

## Common Voice Hindi 28 pilot

Use the [Mozilla Common Voice Scripted Speech Hindi 28 archive](https://mozilladatacollective.com/datasets/cmxnvf0jj00a107o0f9rcrwis).
The importer records permission on the basis of the [Common Voice contributor
terms](https://commonvoice.mozilla.org/en/terms) and the dataset's stated CC0
ASR use. This is source-level documentation, without separate individual
consent forms. Respect the access terms and do not identify speakers.

Install the optional audio and [CPU training dependencies](TINY_CTC.md).
Use the actual download path in place of ARCHIVE and a new output folder.

```sh
python -m scripts.common_voice_pilot ARCHIVE asr_artifacts/cv-hi-trim
python -m speech_engine.training asr_artifacts/cv-hi-trim/tiny.pt --labels asr_artifacts/cv-hi-trim/labels.jsonl --steps 300
python -m speech_engine.evaluation asr_artifacts/cv-hi-trim/tiny.pt --labels asr_artifacts/cv-hi-trim/labels.jsonl --split train
python -m speech_engine.evaluation asr_artifacts/cv-hi-trim/tiny.pt --labels asr_artifacts/cv-hi-trim/labels.jsonl
```

The importer pins the local archive SHA-256 for reproducibility. It selects
six fixed recordings checked by ear against their labels and verifies their
entries in validated.tsv and the official train or dev split. It hashes
anonymous speaker IDs, checks for duplicate PCM and speaker overlap and
builds a versioned manifest and tokenizer. Only the selected MP3s are
decoded. A low-pass filter precedes 32 to 16 kHz downsampling. Conversion
removes only leading digital zeros after PCM16 quantization.

The recorded run used 100 steps followed by 200 more with `--resume`.
Keep the test split untouched. See [the pilot results](../README.md#first-human-speech-experiment).

## Listen offline

After staging either dataset below, run its command from the repository root.

```sh
python -m scripts.listening_review asr_artifacts/english-pilot/review.jsonl
python -m scripts.listening_review asr_artifacts/fleurs-hi/pilot/review.jsonl
```

Open the resulting `listen.html` beside each review file. The generator
checks WAV hashes, shows flagged rows first and refuses to overwrite a page.
Use the line numbers to record corrections separately. The page makes no
changes to the labels or permissions.

## Stage an English listening sample

For a small pipeline check, use [Mini LibriSpeech, OpenSLR 31](https://www.openslr.org/31/)
from the [LibriSpeech corpus](https://www.openslr.org/12/) by V. Panayotov,
G. Chen, D. Povey and S. Khudanpur, licensed under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Install the optional
FLAC reader in a data preparation environment with the speech engine requirements.

```sh
python -m pip install soundfile==0.13.1
python -m scripts.stage_librispeech asr_artifacts/english-pilot
```

The command streams the 333 MB train-clean-5 archive, checks the published
checksum and converts the first four FLACs from each of the first five
speakers to PCM16 WAV. It keeps the original text in `review.jsonl` and
proposes three training speakers and one each for validation and test.
These are local pilot splits. Keep these speakers out of conflicting splits
if you later import more LibriSpeech audio. This small sample of English
audiobooks cannot measure multilingual or conversational accuracy.

Listen to each WAV alongside its text, check attribution and permitted uses,
and record any exclusions. The importer leaves `consent` null because the
corpus license alone does not document individual speaker consent. The
release builder rejects these rows until consent is confirmed. Keep only
reviewed, authorized rows in a separate `labels.jsonl` beside `review.jsonl`.
Keep the source credits and license with any copies.

## Stage Hindi development audio

Use the Hindi development split from [Google FLEURS](https://huggingface.co/datasets/google/fleurs)
by Conneau et al., licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
With the same optional soundfile package installed, run from the project root
in PowerShell.

```powershell
New-Item -ItemType Directory asr_artifacts/fleurs-hi
$source = "https://huggingface.co/datasets/google/fleurs/resolve/main/data/hi_in"
curl.exe -fsSL "$source/dev.tsv" -o asr_artifacts/fleurs-hi/dev.tsv
curl.exe -fsSL "$source/audio/dev.tar.gz" -o asr_artifacts/fleurs-hi/dev.tar.gz
python -m scripts.stage_hindi asr_artifacts/fleurs-hi
```

The converter checks both SHA-256 fingerprints before reading the archive.
It pairs original transcripts with WAVs, checks sample counts and converts
floating-point audio to PCM16. Review `pilot/review.jsonl` alongside
`pilot/audio`. Listen for distortion on rows marked `full_scale` and verify
script and language tags on rows marked `check_scripts`. Review unflagged
clips too. Keep these development examples out of training. Prompt IDs
identify sentences, not speakers. Speaker IDs and consent remain unknown
and block promotion to a reviewed release. Preserve the credits and license.

## Collect local recordings

Record one short sentence per mono 16 kHz PCM16 WAV. Use the prompts below
as a starting point. Ask speakers to speak naturally and label what they
actually said, including repetitions. Listen back for clipping, cut-off
words, long silences and mismatched labels. Replace unusable takes.

## Choose prompts for each speaker

Use languages the speaker knows. Aim for a mix of native-script and
code-switched examples in each split. Have a fluent reviewer check each label.

| Language | Code | Single language | Mixed with English |
| --- | --- | --- | --- |
| Kannada | `kn` | ನೀವು ಯಾವಾಗ ಬರುತ್ತೀರಿ | ನಾಳೆ meeting ಇದೆ |
| Telugu | `te` | మీరు ఎప్పుడు వస్తారు | రేపు meeting ఉంది |
| Tamil | `ta` | நீங்கள் எப்போது வருவீர்கள் | நாளை meeting இருக்கிறது |
| Malayalam | `ml` | നിങ്ങൾ എപ്പോൾ വരും | നാളെ meeting ഉണ്ട് |
| Bengali | `bn` | আপনি কখন আসবেন | কাল meeting আছে |
| Gujarati | `gu` | તમે ક્યારે આવશો | કાલે meeting છે |
| Punjabi (Gurmukhi) | `pa` | ਤੁਸੀਂ ਕਦੋਂ ਆਓਗੇ | ਕੱਲ੍ਹ meeting ਹੈ |
| Odia | `or` | ଆପଣ କେବେ ଆସିବେ | କାଲି meeting ଅଛି |

| Kannada | Telugu | Kannada + English | Telugu + English |
| --- | --- | --- | --- |
| ನನಗೆ ಎರಡು ಟಿಕೆಟ್ ಬೇಕು | నాకు రెండు టికెట్లు కావాలి | ನನ್ನ ticket ಕಳಿಸಿ | నా ticket పంపండి |
| ಹೊರಗೆ ಮಳೆ ಬರುತ್ತಿದೆ | బయట వర్షం పడుతోంది | ಇವತ್ತು traffic ಜಾಸ್ತಿ ಇದೆ | ఈరోజు traffic ఎక్కువగా ఉంది |
| ಮತ್ತೊಮ್ಮೆ ಹೇಳಿ | మళ్లీ చెప్పండి | ಸ್ವಲ್ಪ slow ಆಗಿ ಹೇಳಿ | కొంచెం slow గా చెప్పండి |
| ಬಾಗಿಲು ಮುಚ್ಚಿ | తలుపు మూయండి | ಈ file ಯಾರು ಕಳಿಸಿದರು | ఈ file ఎవరు పంపారు |
| ಸಂಜೆ ಸಿಗೋಣ | సాయంత్రం కలుద్దాం | Friday ರಜೆ ಇದೆಯಾ | Friday సెలవు ఉందా |

| Hindi | Indian English | Hinglish |
| --- | --- | --- |
| आप कब आ रहे हैं | Please call me after lunch | कल की meeting आगे बढ़ा दो |
| मुझे दो टिकट चाहिए | The train leaves at six | मेरा ticket book हुआ क्या |
| बाहर बारिश हो रही है | Is it raining in Pune | आज traffic बहुत है |
| दरवाज़ा बंद कर दो | Please check the address | ये file किसने भेजी |
| चाय में चीनी कम रखना | I will have tea without sugar | एक coffee और ले आना |
| आज छुट्टी है क्या | We have a holiday tomorrow | Friday को छुट्टी है |
| फिर से बोलिए | Could you repeat that slowly | थोड़ा slow बोलो |
| अगला सवाल पढ़िए | Open the second chapter | Django में नया project बनाओ |
| रास्ता कितना लंबा है | We reached home on time | PostgreSQL का backup ले लो |
| शाम को मिलते हैं | I need three more minutes | मुझे five minutes और चाहिए |

## Label and split

Keep WAVs under `asr_artifacts/pilot/audio/`. Create UTF-8
`asr_artifacts/pilot/labels.jsonl` with one JSON object per line.
This example illustrates the schema. Record actual permissions for each source
before marking consent true. The builder checks for a statement of permitted
uses. Review whether those uses cover the intended split yourself.

```json
{"path":"audio/001.wav","speaker":"p01","source":"pilot-session-01","consent":true,"permitted_uses":"local training and evaluation","split":"train","language":"hinglish","text":"कल की meeting आगे बढ़ा दो"}
```

- Use a stable pseudonymous speaker ID across all sources. Assign each speaker
  to exactly one of `train`, `validation` or `test`. For a pilot with five
  speakers, each can read two different rows of the table. Assign three
  speakers to training and one each to validation and test. Freeze those
  assignments before tuning. Training-only builds are allowed for experiments.
- Use `hi` for Hindi, `en` for English or a code from the first table.
  Join codes with `+` for mixed scripts, such as `kn+en`, `te+en` or
  `kn+te+en`. The manifest sorts codes and keeps `hinglish` for `hi+en`.
  All declared scripts must appear. The check uses ASCII letters for English
  and Unicode blocks for the other scripts. It cannot identify languages
  that share a script or verify what was spoken.
- Write familiar Hindi loanwords in Devanagari (टिकट). Keep English switches
  in Latin, use conventional spelling for names and products (Pune, Django),
  and write spelled-out initials as separate letters (A P I). Write numbers
  as spoken (दो or two). Omit editorial punctuation. Normalization preserves
  case and punctuation, applies Unicode NFC and collapses whitespace.

## Build a release

Run from the repository root with the Python environment active.

```sh
python -m speech_engine.data asr_artifacts/pilot/labels.jsonl asr_artifacts/pilot/v1
```

Review counts by split and language. The build rejects repeated PCM even
under different filenames, speaker overlap, malformed labels and invalid
audio. Use a new directory for each revision. Keep the original labels and
audio with each release. Paths in the manifest are relative to the labels
directory. The builder does not copy or convert audio.

- `manifest.jsonl` contains schema version 1, original labels, normalized
  text, sample counts, durations in seconds and SHA-256 of the PCM.
- `tokenizer.json` includes the manifest SHA-256 and characters ordered by
  training frequency with Unicode tie-breaking. Load with
  `Tokenizer.load(path)` from `speech_engine.tokenizer`. ID 0 is the CTC
  blank. IDs 1–256 encode unseen characters via UTF-8 bytes. Learned IDs
  begin at 257. Fallback preserves unseen text during encoding and decoding.
  It does not teach a model to recognize unseen speech.

### Local release limits

Each clip can contain at most nine minutes of mono 16 kHz PCM16 plus 1 MiB
of container overhead. A release accepts up to 1,000,000 records, 64 KiB
per JSONL line including its terminator, 1 GiB of labels and 512 GiB of total
input files including labels. The builder refuses over-budget inputs without
publishing a partial release. These limits apply to the local release builder.
