"""Build a versioned ASR dataset from reviewed JSONL labels and PCM WAVs."""

import argparse
import hashlib
import json
import tempfile
import unicodedata
import wave
from collections import Counter
from pathlib import Path

from .config import RATE, SAMPLE_BYTES
from .tokenizer import Tokenizer

LANGUAGES = json.loads(Path(__file__).with_name("languages.json").read_text("utf-8"))
LETTER_CODES = {
    chr(point): code
    for code, spec in LANGUAGES.items()
    for point in range(int(spec["start"], 16), int(spec["end"], 16) + 1)
    if chr(point).isalpha()
}


def validate_language(label: str, text: str) -> str:
    codes = ["hi", "en"] if label == "hinglish" else label.split("+")
    expected = set(codes)
    if len(expected) != len(codes) or not expected.issubset(LANGUAGES):
        raise ValueError(f"Use distinct language codes from {', '.join(LANGUAGES)}")
    observed = {LETTER_CODES.get(c) for c in text if c.isalpha()}
    if observed != expected:
        raise ValueError("Label scripts disagree with language")
    if expected == {"hi", "en"}:
        return "hinglish"
    return "+".join(sorted(expected))


def normalize(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def inspect_audio(path: Path):
    digest = hashlib.sha256()
    with wave.open(str(path), "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (
            1,
            SAMPLE_BYTES,
            RATE,
        ):
            raise ValueError(f"Expected mono {RATE} Hz PCM16 WAV")
        size = 0
        while block := wav.readframes(RATE):
            digest.update(block)
            size += len(block)
        if not size or size != wav.getnframes() * SAMPLE_BYTES:
            raise ValueError("Empty or truncated WAV")
    return size // SAMPLE_BYTES, digest.hexdigest()


def parse_label(label, root: Path):
    if not isinstance(label, dict):
        raise TypeError("Expected a JSON object")
    if label.get("consent") is not True:
        raise ValueError("Missing confirmed consent")
    row = {"version": 1, "consent": True}
    for key in (
        "path",
        "speaker",
        "source",
        "permitted_uses",
        "split",
        "language",
        "text",
    ):
        value = label.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing or invalid {key}")
        row[key] = value if key == "text" else value.strip()
    if row["split"] not in ("train", "validation", "test"):
        raise ValueError("Expected train, validation or test")
    text = normalize(row["text"])
    row["language"] = validate_language(row["language"], text)
    row["normalized"] = text

    relative = Path(row["path"])
    path = (root / relative).resolve()
    if relative.anchor or not path.is_relative_to(root):
        raise ValueError("Audio path must be relative and inside the dataset")
    row["path"] = relative.as_posix()
    samples, digest = inspect_audio(path)
    row.update(samples=samples, duration_s=samples / RATE, pcm_sha256=digest)
    return row


def read_labels(labels: Path):
    speakers = {}
    recordings = {}
    root = labels.resolve().parent
    with labels.open(encoding="utf-8-sig") as stream:
        for line_number, line in enumerate(stream, 1):
            try:
                row = parse_label(json.loads(line), root)
                speaker = row["speaker"].casefold()
                if speakers.setdefault(speaker, row["split"]) != row["split"]:
                    raise ValueError("Speaker appears in multiple splits")
                first = recordings.setdefault(row["pcm_sha256"], line_number)
                if first != line_number:
                    raise ValueError(f"Duplicate PCM from line {first}")
            except (OSError, EOFError, wave.Error, TypeError, ValueError) as exc:
                raise ValueError(
                    f"{labels}:{line_number}: {exc or 'Invalid WAV'}"
                ) from exc
            yield row


def build(labels: Path, output: Path):
    if output.exists():
        raise ValueError(f"Choose a new dataset version directory: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    counts = Counter()
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        release = Path(tmp) / "release"
        release.mkdir()
        manifest = release / "manifest.jsonl"
        with manifest.open("w", encoding="utf-8", newline="\n") as stream:
            for row in read_labels(labels):
                counts[row["split"], row["language"]] += 1
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")

        with manifest.open(encoding="utf-8") as stream:
            tokenizer = Tokenizer.fit(
                row["normalized"]
                for row in map(json.loads, stream)
                if row["split"] == "train"
            )
        with manifest.open("rb") as stream:
            fingerprint = hashlib.file_digest(stream, "sha256").hexdigest()
        spec = {
            "version": 1,
            "manifest_sha256": fingerprint,
            "characters": tokenizer.characters,
        }
        (release / "tokenizer.json").write_text(
            json.dumps(spec, ensure_ascii=False, indent=2),
            encoding="utf-8",
            newline="\n",
        )
        release.rename(output)
    return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    try:
        counts = build(args.labels, args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    for (split, language), count in sorted(counts.items()):
        print(f"{split} {language}: {count} clips")
