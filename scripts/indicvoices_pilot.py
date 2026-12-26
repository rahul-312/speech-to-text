"""Build a local Hindi pilot from the pinned IndicVoices staging output."""

import argparse
import hashlib
import json
import re
from collections import Counter
from itertools import pairwise
from pathlib import Path

from scripts.stage_indicvoices import REPO, REVISION
from speech_engine.config import HOP, RATE, WINDOW
from speech_engine.data import build, inspect_audio, normalize, validate_language

SOURCE = f"https://huggingface.co/datasets/{REPO} {REVISION} hindi/train row "
REVIEW_SHA256 = "33b58142534a104ca77da9bae37706f14a7895415ab26531e197d13528253dc8"
CONSENT = "Source-level participant consent documented in https://arxiv.org/abs/2403.01926 section 4.4"


def eligible(samples, text):
    frames = 1 + (max(0, samples - WINDOW) + HOP - 1) // HOP
    required = len(text) + sum(a == b for a, b in pairwise(text))
    return RATE <= samples <= 20 * RATE and required <= (frames + 3) // 4


def speaker_split(speaker):
    # Reserve one eighth of the speaker hash space across all runs.
    return "validation" if speaker[3] in "01" else "train"


def select(root):
    rejected = Counter()
    selected = []
    with (root / "review.jsonl").open("rb") as stream:
        for row in map(json.loads, stream):
            number = row["source"].removeprefix(SOURCE)
            if (
                not number.isdecimal()
                or row["path"] != f"audio/{int(number):06}.wav"
                or not re.fullmatch(r"iv-[0-9a-f]{64}", row["speaker"])
                or row["language"] != "hi"
                or row["split"] != "train"
                or row["consent"] is not None
                or "AI4Bharat IndicVoices CC BY 4.0" not in row["permitted_uses"]
            ):
                raise ValueError("Expected unmodified pinned Hindi staging metadata")
            if row["flags"]:
                rejected["flagged"] += 1
                continue
            text = normalize(row["text"])
            validate_language("hi", text)
            samples, digest = inspect_audio(root / row["path"])
            if digest != row["pcm_sha256"]:
                raise ValueError("Staged PCM changed")
            if not eligible(samples, text):
                rejected["duration_or_alignment"] += 1
                continue
            row["split"] = speaker_split(row["speaker"])
            row["consent"] = True
            row["permitted_uses"] += f". Local ASR training and evaluation. {CONSENT}."
            row["duration_s"] = samples / RATE
            selected.append(row)
    return selected, rejected


def prepare(root):
    rows, rejected = select(root)
    summary = {}
    for split in ("train", "validation"):
        group = [r for r in rows if r["split"] == split]
        summary[split] = {
            "clips": len(group),
            "speakers": len({r["speaker"] for r in group}),
            "seconds": sum(r["duration_s"] for r in group),
        }
    if (
        summary["train"]["seconds"] < 1800
        or summary["train"]["speakers"] < 20
        or not summary["validation"]["clips"]
    ):
        raise ValueError(f"Insufficient coverage: {summary}")
    # The source-level consent decision applies only to this exact pilot.
    with (root / "review.jsonl").open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != REVIEW_SHA256:
            raise ValueError("Staging manifest differs from the pinned Hindi pilot")
    labels = root / "labels.jsonl"
    with labels.open("x", encoding="utf-8", newline="\n") as out:
        for row in rows:
            out.write(json.dumps(row, ensure_ascii=False) + "\n")
    build(labels, root / "v1")
    return {**summary, "rejected": rejected}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(prepare(parser.parse_args().root)))
