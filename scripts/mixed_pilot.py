"""Combine the Hindi pilot with offline speech fixtures for a local diagnostic."""

import argparse
import json
import shutil
import tempfile
import wave
from pathlib import Path

from speech_engine.config import RATE
from speech_engine.data import build, inspect_audio, read_labels


def pcm(path):
    with wave.open(str(path)) as audio:
        return audio.readframes(audio.getnframes())


def combine(hindi, prompts, output):
    if output.exists():
        raise FileExistsError(output)
    rows = []
    short = {"train": [], "validation": []}
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / "mixed"
        root.mkdir()
        for i, row in enumerate(read_labels(hindi)):
            if row["language"] != "hi" or row["split"] not in short:
                continue
            name = f"hi-{i}.wav"
            shutil.copyfile(hindi.parent / row["path"], root / name)
            row["path"] = name
            rows.append(row)
            if 1.5 <= row["duration_s"] <= 6:
                short[row["split"]].append(row)
        lines = (prompts / "prompts.jsonl").read_text("utf-8-sig").splitlines()
        for i, prompt in enumerate(map(json.loads, lines)):
            split = prompt["split"]
            name = prompt["path"]
            if (
                Path(name).name != name
                or not name.startswith("en-")
                or not name.endswith(".wav")
            ):
                raise ValueError("Invalid prompt path")
            size, _ = inspect_audio(prompts / name)
            if size > 6 * RATE:
                raise ValueError("Long synthetic prompt")
            shutil.copyfile(prompts / name, root / name)
            source = "Synthetic Windows speech: " + prompt["voice"]
            rows.append(
                {
                    "path": name,
                    "speaker": prompt["voice"],
                    "language": "en",
                    "split": split,
                    "text": prompt["text"],
                    "source": source,
                    "permitted_uses": "Local synthetic diagnostic",
                    "consent": True,
                }
            )
            if not short[split] or (split == "train" and i % 2):
                continue
            hi = short[split].pop()
            parts = [hi, prompt] if i % 4 < 2 else [prompt, hi]
            path = f"mixed-{i}.wav"
            with wave.open(str(root / path), "wb") as audio:
                audio.setparams((1, 2, RATE, 0, "NONE", ""))
                audio.writeframes(
                    bytes(RATE // 5).join(pcm(root / r["path"]) for r in parts)
                )
            rows.append(
                {
                    **hi,
                    "path": path,
                    "source": hi["source"] + " joined with " + source,
                    "language": "hinglish",
                    "text": " ".join(r["text"] for r in parts),
                }
            )
        labels = root / "labels.jsonl"
        with labels.open("x", encoding="utf8") as stream:
            for row in rows:
                print(
                    json.dumps(
                        {
                            k: row[k]
                            for k in (
                                "path",
                                "speaker",
                                "language",
                                "split",
                                "text",
                                "source",
                                "consent",
                                "permitted_uses",
                            )
                        },
                        ensure_ascii=False,
                    ),
                    file=stream,
                )
        counts = build(labels, root / "v1")
        root.rename(output)
        return counts


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("hindi", "prompts", "output"):
        parser.add_argument(name, type=Path)
    print(combine(**vars(parser.parse_args())))
