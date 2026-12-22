"""Prepare six fixed Hindi Common Voice 28 clips for the tiny CPU check."""

import argparse
import csv
import hashlib
import io
import json
import tarfile
import tempfile
import wave
from pathlib import Path

import numpy as np

from speech_engine.config import RATE
from speech_engine.data import build

ROOT = "cv-corpus-28.0-2026-12-04/hi/"
ARCHIVE = "4efd3f737e27a90c9d179870d315c3d7b161bcb2ee6f67926b935c09faa25422"
SPLITS = {
    "train": ("26116143", "26115958", "26041021", "26350801"),
    "dev": ("27860191", "25242540"),
}
SOURCE = "https://mozilladatacollective.com/datasets/cmxnvf0jj00a107o0f9rcrwis"


def resample(samples, rate):
    if (
        rate != 2 * RATE
        or samples.ndim != 1
        or not 0 < len(samples) <= 3 * rate
        or not np.isfinite(samples).all()
        or not samples.any()
    ):
        raise ValueError("Expected short, non-silent mono 32 kHz audio")
    # Low pass at 7.5 kHz before decimation. Center the symmetric FIR to
    # compensate its delay during offline dataset conversion.
    cutoff = 2 * 7500 / rate
    kernel = np.sinc(cutoff * np.arange(-96, 97)) * np.kaiser(193, 8.6)
    filtered = np.convolve(np.pad(samples, 96), kernel / kernel.sum(), "valid")[::2]
    pcm = np.rint(filtered * 32768)
    if pcm.min() < -32768 or pcm.max() > 32767 or not pcm.any():
        raise ValueError("Conversion would clip or produce silence")
    # Discard only digital silence. Keep every nonzero sample, even at
    # very low amplitude, so a quiet consonant survives conversion.
    return pcm[np.argmax(pcm != 0) :].astype("<i2").tobytes()


def select(archive):
    selected = {
        f"common_voice_hi_{key}.mp3": split
        for split, keys in SPLITS.items()
        for key in keys
    }
    labels, clips = {}, {}
    with tarfile.open(archive, "r|gz") as stream:
        for member in stream:
            if not member.isfile():
                continue
            name = member.name.removeprefix(ROOT)
            if name in ("train.tsv", "dev.tsv", "validated.tsv"):
                rows = io.StringIO(stream.extractfile(member).read().decode("utf-8"))
                labels[name] = {
                    r["path"]: r
                    for r in csv.DictReader(
                        rows, delimiter="\t", quoting=csv.QUOTE_NONE
                    )
                    if r["path"] in selected
                }
            elif name.startswith("clips/") and name[6:] in selected:
                clips[name[6:]] = stream.extractfile(member).read()
    for name, split in selected.items():
        row = labels[split + ".tsv"][name]
        if (
            row != labels["validated.tsv"][name]
            or not row["client_id"]
            or int(row["up_votes"]) < 2
            or row["down_votes"] != "0"
        ):
            raise ValueError(f"Unverified clip {name}")
        yield name, split, row, clips[name]


def stage(archive, output):
    import soundfile as sf

    if output.exists():
        raise FileExistsError(output)
    with archive.open("rb") as source:
        if hashlib.file_digest(source, "sha256").hexdigest() != ARCHIVE:
            raise ValueError("Expected the pinned Common Voice Hindi 28 archive")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / "pilot"
        (root / "audio").mkdir(parents=True)
        rows = []
        for name, split, row, audio in select(archive):
            samples, rate = sf.read(io.BytesIO(audio))
            pcm = resample(samples, rate)
            path = root / "audio" / Path(name).with_suffix(".wav")
            with wave.open(str(path), "wb") as wav:
                wav.setparams((1, 2, RATE, 0, "NONE", ""))
                wav.writeframes(pcm)
            rows.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "speaker": "cv-"
                    + hashlib.sha256(row["client_id"].encode()).hexdigest(),
                    "language": "hi",
                    "split": "train" if split == "train" else "validation",
                    "text": row["sentence"],
                    "source": f"{SOURCE} {name}",
                    "consent": True,
                    "permitted_uses": "Common Voice contributor terms https://commonvoice.mozilla.org/en/terms "
                    "CC0 ASR training and evaluation. No speaker identification.",
                }
            )
        labels = root / "labels.jsonl"
        labels.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
            encoding="utf-8",
            newline="\n",
        )
        counts = build(labels, root / "v1")
        root.rename(output)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(stage(args.archive, args.output))
