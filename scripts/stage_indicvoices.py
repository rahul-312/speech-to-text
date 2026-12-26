"""Stream a bounded sample of IndicVoices Hindi for local listening review."""

import argparse
import hashlib
import io
import json
import os
import tempfile
from collections import Counter
from itertools import islice
from pathlib import Path

import numpy as np

from scripts.listening_review import generate
from speech_engine.config import RATE
from speech_engine.data import inspect_audio, validate_language

REPO = "ai4bharat/IndicVoices"
REVISION = "c96f9088f138cf89d419da7e8e643e1f05c00a87"
ROOT = Path(__file__).resolve().parents[1]


def stream():
    from dotenv import dotenv_values

    token = os.getenv("HF_TOKEN") or dotenv_values(ROOT / ".env").get("HF_TOKEN")
    if not token:
        raise ValueError("Set HF_TOKEN in the environment or project .env")
    from datasets import Audio, load_dataset

    rows = load_dataset(
        REPO, "hindi", split="train", revision=REVISION, streaming=True, token=token
    )
    return rows.cast_column("audio_filepath", Audio(decode=False))


def candidate(row, scanned, speaker, text, pilot, remaining=20 * RATE):
    """Write one eligible PCM clip and return its source metadata."""
    import soundfile as sf

    raw = row["audio_filepath"]["bytes"]
    if not raw or len(raw) > 4_000_000:
        return None
    with sf.SoundFile(io.BytesIO(raw)) as audio:
        if audio.samplerate != RATE or audio.channels != 1:
            return None
        if not 0 < len(audio) <= min(20 * RATE, remaining):
            return None
        samples = audio.read(dtype="float32")
    if not np.isfinite(samples).all() or not samples.any():
        return None
    path = pilot / "audio" / f"{scanned:06}.wav"
    sf.write(path, samples, RATE, subtype="PCM_16")
    size, digest = inspect_audio(path)
    flags = ["full_scale"] if np.max(np.abs(samples)) >= 1 else []
    try:
        validate_language("hi", text)
    except ValueError:
        flags.append("check_scripts")
    return {
        "source": f"https://huggingface.co/datasets/{REPO} {REVISION} hindi/train row {scanned}",
        "permitted_uses": "AI4Bharat IndicVoices CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ (converted to PCM16)",
        "path": f"audio/{path.name}",
        "speaker": "iv-" + hashlib.sha256(speaker.encode()).hexdigest(),
        "language": "hi",
        "text": text,
        "split": "train",
        "consent": None,
        "duration_s": size / RATE,
        "pcm_sha256": digest,
        "flags": flags,
    }


def stage(rows, output, *, seconds=60, scan=200, per_speaker=3):
    if output.exists():
        raise FileExistsError(output)
    if not (1 <= seconds <= 2700 and 1 <= scan <= 10000 and per_speaker > 0):
        raise ValueError(
            "Expected 1-2700 seconds, 1-10000 rows and a positive speaker cap"
        )
    output.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    seen = set()
    total = scanned = 0
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        pilot = Path(tmp) / "pilot"
        (pilot / "audio").mkdir(parents=True)
        labels = pilot / "review.jsonl"
        with labels.open("w", encoding="utf-8", newline="\n") as out:
            for scanned, row in enumerate(islice(rows, scan), 1):
                speaker = (row["speaker_id"] or "").strip()
                text = (row["verbatim"] or "").strip() or (row["text"] or "").strip()
                if not speaker or not text or counts[speaker] >= per_speaker:
                    continue
                record = candidate(
                    row, scanned, speaker, text, pilot, seconds * RATE - total
                )
                if record is None:
                    continue
                digest = record["pcm_sha256"]
                if digest in seen:
                    (pilot / record["path"]).unlink()
                    continue
                seen.add(digest)
                counts[speaker] += 1
                total += round(record["duration_s"] * RATE)
                out.write(json.dumps(record, ensure_ascii=False) + "\n")
                if total == seconds * RATE:
                    break
        if not seen:
            raise ValueError("No eligible Hindi audio within scan limit")
        generate(labels)
        pilot.rename(output)
    return {
        "scanned": scanned,
        "clips": len(seen),
        "speakers": len(counts),
        "seconds": total / RATE,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seconds", type=int, default=60)
    parser.add_argument("--scan", type=int, default=200)
    parser.add_argument("--per-speaker", type=int, default=3)
    args = parser.parse_args()
    print(
        json.dumps(
            stage(
                stream(),
                args.output,
                seconds=args.seconds,
                scan=args.scan,
                per_speaker=args.per_speaker,
            )
        )
    )
