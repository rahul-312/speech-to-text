"""Convert the pinned FLEURS hi_in development files into a listening set."""

import argparse
import hashlib
import io
import json
import re
import tarfile
import tempfile
from pathlib import Path

import numpy as np

from speech_engine.config import RATE
from speech_engine.data import inspect_audio, validate_language

FILES = {
    "dev.tar.gz": "9adbca6d6fc70e40c121910941bcd7c8906eee60b402b6d21b4bd160e20030c7",
    "dev.tsv": "cea87c57a37a0d38ed0afce30e68a35ad7b3945414648430fee09a54ca7b72ba",
}


def convert(root, output):
    import soundfile as sf

    labels = {}
    for line in (root / "dev.tsv").read_text("utf-8").splitlines():
        prompt, name, text, _, _, count, _ = line.split("\t")
        if not re.fullmatch(r"[0-9]+\.wav", name) or name in labels:
            raise ValueError(f"Invalid or repeated filename {name}")
        labels[name] = prompt, text, int(count)
    seen = set()
    with tarfile.open(root / "dev.tar.gz", "r|gz") as archive:
        for member in archive:
            if not member.isfile():
                continue
            name = Path(member.name).name
            if name not in labels or member.size > 4_000_000:
                raise ValueError(f"Unexpected audio {name}")
            prompt, text, count = labels.pop(name)
            raw = archive.extractfile(member).read()
            samples, rate = sf.read(io.BytesIO(raw), dtype="float32")
            if (
                rate != RATE
                or samples.shape != (count,)
                or not samples.any()
                or not np.isfinite(samples).all()
            ):
                raise ValueError(f"Unexpected samples {name}")
            path = output / "audio" / name
            sf.write(path, samples, RATE, subtype="PCM_16")
            _, fingerprint = inspect_audio(path)
            if fingerprint in seen:
                raise ValueError(f"Repeated PCM {name}")
            seen.add(fingerprint)
            flags = []
            if np.max(np.abs(samples)) >= 1:
                flags.append("full_scale")
            try:
                validate_language("hi", text)
            except ValueError:
                flags.append("check_scripts")
            yield {
                "source": f"Google FLEURS https://huggingface.co/datasets/google/fleurs hi_in/dev/{name}",
                "permitted_uses": "CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ (float to PCM16)",
                "path": f"audio/{name}",
                "prompt_id": prompt,
                "text": text,
                "consent": None,
                "speaker": None,
                "language": "hi",
                "split": "validation",
                "duration_s": count / RATE,
                "pcm_sha256": fingerprint,
                "flags": flags,
            }
    if labels:
        raise ValueError("Missing audio for one or more transcripts")


def stage(root):
    output = root / "pilot"
    if output.exists():
        raise FileExistsError(output)
    for name, expected in FILES.items():
        with (root / name).open("rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != expected:
                raise ValueError(f"Checksum mismatch for {name}")
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        pilot = Path(tmp) / "pilot"
        (pilot / "audio").mkdir(parents=True)
        with (pilot / "review.jsonl").open("w", encoding="utf-8", newline="\n") as out:
            for row in convert(root, pilot):
                out.write(json.dumps(row, ensure_ascii=False) + "\n")
        pilot.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    stage(parser.parse_args().root)
