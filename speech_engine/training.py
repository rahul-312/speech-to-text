"""CPU wiring experiment. Memorize two generated sounds or a tiny reviewed batch."""

import argparse
import hashlib
import json
import tempfile
import wave
from itertools import pairwise
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F

from .audio import FeatureStream
from .config import RATE, SAMPLES_PER_CHUNK
from .data import read_labels
from .model import TinyCTC, greedy_ids
from .tokenizer import Tokenizer


def features(pcm):
    stream = FeatureStream()
    step = SAMPLES_PER_CHUNK * 2
    frames = [stream.push(pcm[i : i + step]) for i in range(0, len(pcm), step)]
    return torch.from_numpy(np.concatenate([*frames, stream.finish()]))


def tones():
    # Exercise UTF-8 labels and order with deterministic audio.
    t = np.arange(RATE // 5) / RATE
    sounds = {
        c: 8000 * np.sin(2 * np.pi * hz * t)
        for c, hz in zip("aक", (300, 900), strict=True)
    }
    for text in ("aक", "कa"):
        pcm = np.concatenate([sounds[c] for c in text]).astype("<i2").tobytes()
        yield features(pcm), text


def read_features(root, row):
    with wave.open(str(root / row["path"])) as wav:
        pcm = wav.readframes(row["samples"])
    if hashlib.sha256(pcm).hexdigest() != row["pcm_sha256"]:
        raise ValueError("Audio changed during validation")
    return features(pcm)


def reviewed(labels, *, evaluation_rows=None, split="validation"):
    """Validate every row before fitting. Bound this CPU experiment to tiny sets."""
    duration = 0
    for row in read_labels(labels):
        if evaluation_rows is not None and row["split"] == split:
            if row["duration_s"] > 20 or len(row["normalized"]) > 2000:
                raise ValueError("Use short clips for the CPU pilot")
            evaluation_rows.append(row)
        if row["split"] != "train":
            continue
        duration += row["duration_s"]
        if row["duration_s"] > 20 or duration > 120:
            raise ValueError("Use clips up to 20 s and a training batch up to 120 s")
        yield read_features(labels.resolve().parent, row), row["normalized"]


def prepare(examples):
    tokenizer = Tokenizer.fit(text for _, text in examples)
    frames = torch.cat([x for x, _ in examples])
    std, mean = torch.std_mean(frames, dim=0, correction=0)
    std = std.clamp_min(1e-5)
    batch = []
    digest = hashlib.sha256()
    for x, text in examples:
        ids = tokenizer.encode(text)
        repeats = sum(a == b for a, b in pairwise(ids))
        if len(ids) + repeats > (len(x) + 3) // 4:
            raise ValueError("Insufficient CTC steps for transcript")
        digest.update(hashlib.sha256(x.numpy().tobytes()).digest())
        digest.update(hashlib.sha256(text.encode()).digest())
        batch.append(((x - mean) / std, torch.tensor(ids)))
    return tokenizer, mean, std, batch, digest.hexdigest()


def train(examples, checkpoint, steps, resume=False):
    if steps < 1:
        raise ValueError("Expected positive step count")
    if checkpoint.exists() and not resume:
        raise FileExistsError(checkpoint)
    tokenizer, mean, std, batch, fingerprint = prepare(examples)
    torch.manual_seed(42)
    model = TinyCTC(tokenizer.size)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002)
    start = 0
    if resume:
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
        if (
            state["version"] != 1
            or state["batch"] != fingerprint
            or state["characters"] != tokenizer.characters
        ):
            raise ValueError("Incompatible checkpoint or training batch")
        model.load_state_dict(state["model"])
        optimizer.load_state_dict(state["optimizer"])
        start = state["step"]
    for _ in range(steps):
        optimizer.zero_grad()
        for x, target in batch:
            logits = model(x.unsqueeze(0)).transpose(0, 1)
            loss = F.ctc_loss(
                logits.log_softmax(-1), target, [len(logits)], [len(target)]
            )
            (loss / len(batch)).backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 5, error_if_nonfinite=True)
        optimizer.step()
    model.eval()
    with torch.no_grad():
        exact = sum(
            greedy_ids(model(x[None])[0]) == target.tolist() for x, target in batch
        )
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=checkpoint.parent) as temp:
        path = Path(temp) / "tiny.pt"
        torch.save(
            {
                "version": 1,
                "step": start + steps,
                "batch": fingerprint,
                "model": model.state_dict(),
                "optimizer": optimizer.state_dict(),
                "characters": tokenizer.characters,
                "mean": mean,
                "std": std,
            },
            path,
        )
        path.replace(checkpoint)
    return {"steps": start + steps, "exact": exact, "examples": len(batch)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument(
        "--labels", type=Path, help="Reviewed JSONL. Defaults to generated tones."
    )
    parser.add_argument("--steps", type=int, default=100)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()
    torch.set_num_threads(1)
    examples = list(reviewed(args.labels) if args.labels else tones())
    print(json.dumps(train(examples, args.checkpoint, args.steps, args.resume)))
