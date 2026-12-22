# Prepare multilingual recordings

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
