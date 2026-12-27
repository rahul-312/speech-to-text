"""Stage a small English listening audit from OpenSLR 31. No training release."""

import argparse
import hashlib
import io
import json
import re
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from speech_engine.config import RATE
from speech_engine.data import inspect_audio, validate_language

URL = "https://openslr.trmal.net/resources/31/train-clean-5.tar.gz"
# Published by OpenSLR in resources/31/md5sum.txt.
CHECKSUM = "5df7d4e78065366204ca6845bb08f490"
SPLITS = ("train", "train", "train", "validation", "test")
PER_SPEAKER = 4


def select_clips(stream, per_speaker=PER_SPEAKER):
    """Read sequentially. Never extract archive paths or links to disk."""
    clips = {}
    labels = {}
    with tarfile.open(fileobj=stream, mode="r|gz", bufsize=128 * 1024) as archive:
        for member in archive:
            if not member.isfile():
                continue
            name = Path(member.name).name
            if name.endswith(".trans.txt") and member.size <= 1024**2:
                for line in archive.extractfile(member).read().decode().splitlines():
                    key, text = line.split(maxsplit=1)
                    if key in labels:
                        raise ValueError(f"Duplicate label {key}")
                    labels[key] = text
            match = re.fullmatch(r"([0-9]+)-[0-9]+-[0-9]+\.flac", name)
            if not match or member.size > 1024**2:
                continue
            speaker = match[1]
            if speaker not in clips and len(clips) == len(SPLITS):
                continue
            group = clips.setdefault(speaker, {})
            if len(group) < per_speaker:
                group[name[:-5]] = archive.extractfile(member).read()

    if len(clips) != len(SPLITS) or any(len(g) != PER_SPEAKER for g in clips.values()):
        raise ValueError("Incomplete pilot sample")
    for speaker, split in zip(clips, SPLITS, strict=True):
        for key, data in clips[speaker].items():
            if key not in labels:
                raise ValueError(f"Missing label {key}")
            validate_language("en", labels[key])
            yield key, speaker, split, labels[key], data


def download(per_speaker=PER_SPEAKER):
    digest = hashlib.md5(usedforsecurity=False)

    class Reader:
        def read(self, size):
            block = response.read(size)
            digest.update(block)
            return block

    with urllib.request.urlopen(URL, timeout=60) as response:
        reader = Reader()
        clips = list(select_clips(reader, per_speaker))
        while reader.read(128 * 1024):
            pass
    if digest.hexdigest() != CHECKSUM:
        raise ValueError("OpenSLR archive checksum mismatch")
    return clips


def stage(output: Path, *, per_speaker=PER_SPEAKER, pilot_only=False):
    import soundfile as sf

    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / "pilot"
        (root / "audio").mkdir(parents=True)
        seen = set()
        with (root / "review.jsonl").open(
            "w", encoding="utf-8", newline="\n"
        ) as review:
            for key, speaker, split, text, data in download(per_speaker):
                if pilot_only and split == "test":
                    continue
                with sf.SoundFile(io.BytesIO(data)) as audio:
                    if pilot_only and audio.frames > 20 * RATE:
                        continue
                    if (
                        audio.format,
                        audio.subtype,
                        audio.channels,
                        audio.samplerate,
                    ) != (
                        "FLAC",
                        "PCM_16",
                        1,
                        RATE,
                    ) or not 0 < audio.frames <= 30 * RATE:
                        raise ValueError(f"Unexpected audio format or duration {key}")
                    samples = audio.read(audio.frames, dtype="int16")
                    if len(samples) != audio.frames or not samples.any():
                        raise ValueError(f"Truncated or silent clip {key}")
                path = root / "audio" / f"{key}.wav"
                sf.write(path, samples, RATE, subtype="PCM_16")
                count, fingerprint = inspect_audio(path)
                if fingerprint in seen:
                    raise ValueError(f"Duplicate audio {key}")
                seen.add(fingerprint)
                row = {
                    "path": path.relative_to(root).as_posix(),
                    "speaker": f"librispeech-{speaker}",
                    "source": f"Mini LibriSpeech https://www.openslr.org/31/ train-clean-5 {key}",
                    "permitted_uses": "CC BY 4.0 https://creativecommons.org/licenses/by/4.0/ (FLAC converted to WAV)",
                    "consent": None,
                    "split": split,
                    "language": "en",
                    "text": text,
                    "duration_s": count / RATE,
                    "pcm_sha256": fingerprint,
                }
                review.write(json.dumps(row) + "\n")
        root.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    stage(parser.parse_args().output)
