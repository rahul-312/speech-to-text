"""Build a speaker-disjoint Hindi corpus directly from pinned IndicVoices."""

import argparse
import hashlib
import json
import shutil
import tempfile
from collections import Counter
from itertools import islice
from pathlib import Path

from scripts.indicvoices_pilot import CONSENT, eligible, speaker_split
from scripts.stage_indicvoices import REVISION, candidate, stream
from speech_engine.config import RATE, SAMPLE_BYTES
from speech_engine.data import build, normalize


def check_space(root, seconds):
    # Allow for partial final clips, manifests and WAV headers on top of PCM.
    required = (seconds + 40) * RATE * SAMPLE_BYTES + 64 * 1024**2
    reserve = 2 * 1024**3
    free = shutil.disk_usage(root).free
    if free < required + reserve:
        raise OSError(
            f"Need {(required + reserve) / 1024**3:.2f} GiB free including "
            f"2 GiB reserve, found {free / 1024**3:.2f} GiB"
        )


def collect(root, targets, scan, per_speaker):
    totals = Counter()
    speakers = {split: Counter() for split in targets}
    seen = set()
    texts = {}
    scanned = 0
    (root / "audio").mkdir()
    with (root / "labels.jsonl").open("x", encoding="utf8", newline="\n") as labels:
        for scanned, raw in enumerate(islice(stream(), scan), 1):
            speaker = (raw["speaker_id"] or "").strip()
            text = (raw["verbatim"] or "").strip() or (raw["text"] or "").strip()
            if not speaker or not text:
                continue
            speaker_id = "iv-" + hashlib.sha256(speaker.encode()).hexdigest()
            split = speaker_split(speaker_id)
            normalized = normalize(text)
            if (
                totals[split] >= targets[split] * RATE
                or speakers[split][speaker_id] >= per_speaker
                or texts.get(normalized, split) != split
            ):
                continue
            row = candidate(raw, scanned, speaker, text, root)
            if row is None:
                continue
            samples = round(row["duration_s"] * RATE)
            digest = row["pcm_sha256"]
            if row["flags"] or digest in seen or not eligible(samples, normalized):
                (root / row["path"]).unlink()
                continue
            seen.add(digest)
            texts[normalized] = split
            speakers[split][speaker_id] += 1
            totals[split] += samples
            row.update(split=split, consent=True)
            row["permitted_uses"] += f". Local ASR training and evaluation. {CONSENT}."
            labels.write(json.dumps(row, ensure_ascii=False) + "\n")
            if len(seen) % 100 == 0:
                remaining = sum(
                    max(0, seconds - totals[k] / RATE) for k, seconds in targets.items()
                )
                check_space(root, remaining)
                print(
                    f"Scanned {scanned}, retained {len(seen)}, {remaining:.1f} seconds to go",
                    flush=True,
                )
            if all(totals[k] >= seconds * RATE for k, seconds in targets.items()):
                break
        else:
            raise ValueError(
                f"Insufficient audio after {scanned} rows: {dict(totals)} samples"
            )
    return {
        "revision": REVISION,
        "scanned": scanned,
        "per_speaker": per_speaker,
        "splits": {
            k: {
                "seconds": totals[k] / RATE,
                "speakers": len(counts),
                "clips": counts.total(),
            }
            for k, counts in speakers.items()
        },
    }


def import_corpus(
    output, train_seconds=36000, validation_seconds=1800, scan=50000, per_speaker=10
):
    if output.exists():
        raise FileExistsError(output)
    if min(train_seconds, validation_seconds, scan, per_speaker) <= 0:
        raise ValueError("All limits must be positive")
    output.parent.mkdir(parents=True, exist_ok=True)
    targets = {"train": train_seconds, "validation": validation_seconds}
    check_space(output.parent, sum(targets.values()))
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / "corpus"
        root.mkdir()
        result = collect(root, targets, scan, per_speaker)
        build(root / "labels.jsonl", root / "v1")
        (root / "summary.json").write_text(
            json.dumps(result, indent=2), encoding="utf8"
        )
        root.rename(output)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--train-seconds", type=int, default=36000)
    parser.add_argument("--validation-seconds", type=int, default=1800)
    parser.add_argument("--scan", type=int, default=50000)
    parser.add_argument("--per-speaker", type=int, default=10)
    print(json.dumps(import_corpus(**vars(parser.parse_args())), indent=2))
