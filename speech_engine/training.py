"""Train a tiny CPU Conformer on reviewed speech or generated tones."""

import argparse
import hashlib
import json
import math
import tempfile
import wave
from functools import partial
from itertools import pairwise
from pathlib import Path

import numpy as np
import torch
from torch.nn import functional as F
from torch.nn.utils.rnn import pad_sequence
from torch.utils.data import DataLoader, Dataset

from .audio import FeatureStream
from .augmentation import change_speed, mask_features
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


def required_steps(text):
    return len(text) + sum(a == b for a, b in pairwise(text))


def read_features(root, row, speed=10):
    with wave.open(str(root / row["path"])) as wav:
        pcm = wav.readframes(row["samples"])
    if hashlib.sha256(pcm).hexdigest() != row["pcm_sha256"]:
        raise ValueError("Audio changed during validation")
    if speed != 10 and len(pcm) * 10 <= 2 * RATE * 20 * speed:
        candidate = features(change_speed(pcm, speed))
        if TinyCTC.output_lengths(len(candidate)) >= required_steps(row["normalized"]):
            return candidate
    return features(pcm)


class Recordings(Dataset):
    """Keep validated metadata in memory and extract one clip on demand."""

    def __init__(self, root, rows, rng=None):
        self.root = root
        self.rows = rows
        self.rng = rng

    def __len__(self):
        return len(self.rows)

    def __getitem__(self, index):
        row = self.rows[index]
        speed = 10 if self.rng is None else int(self.rng.integers(9, 12))
        return read_features(self.root, row, speed), row["normalized"]


def reviewed(labels, *, evaluation_rows=None, split="validation"):
    rows = []
    for row in read_labels(labels):
        selected = evaluation_rows is not None and row["split"] == split
        if (selected or row["split"] == "train") and (
            row["duration_s"] > 20 or len(row["normalized"]) > 2000
        ):
            raise ValueError("Use clips up to 20 seconds and 2000 characters")
        if selected:
            evaluation_rows.append(row)
        if row["split"] == "train":
            rows.append(row)
    return Recordings(labels.resolve().parent, rows)


def prepare(examples):
    """Merge per-clip moments, weighting each unpadded frame equally."""
    count = 0
    mean = m2 = 0
    texts = []
    digest = hashlib.sha256()
    for x, text in examples:
        # Every training character gets a single token in Tokenizer.fit.
        if required_steps(text) > TinyCTC.output_lengths(len(x)):
            raise ValueError("Insufficient CTC steps for transcript")
        texts.append(text)
        variance, center = torch.var_mean(x.double(), dim=0, correction=0)
        delta = center - mean
        total = count + len(x)
        m2 = m2 + variance * len(x) + delta.square() * count * len(x) / total
        mean = mean + delta * len(x) / total
        count = total
        digest.update(hashlib.sha256(x.numpy().tobytes()).digest())
        digest.update(hashlib.sha256(text.encode()).digest())
    tokenizer = Tokenizer.fit(texts)
    std = (m2 / count).sqrt().float().clamp_min(1e-5)
    return tokenizer, mean.float(), std, digest.hexdigest()


def collate(examples, tokenizer, mean, std, rng=None):
    frames = [(x - mean) / std for x, _ in examples]
    if rng is not None:
        frames = [mask_features(x, rng) for x in frames]
    targets = [torch.tensor(tokenizer.encode(text)) for _, text in examples]
    return (
        pad_sequence(frames, batch_first=True),
        torch.tensor([len(x) for x in frames]),
        torch.cat(targets),
        torch.tensor([len(t) for t in targets]),
    )


def batch_loss(model, batch):
    frames, lengths, targets, target_lengths = batch
    logits = model(frames, lengths).transpose(0, 1)
    return F.ctc_loss(
        logits.log_softmax(-1), targets, model.output_lengths(lengths), target_lengths
    )


def save_checkpoint(checkpoint, state):
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=checkpoint.parent) as temp:
        path = Path(temp) / "tiny.pt"
        torch.save(state, path)
        path.replace(checkpoint)


@torch.inference_mode()
def validate(model, validation, tokenizer, mean, std):
    from .evaluation import score

    model.eval()

    def predictions():
        for row, (x, text) in zip(validation.rows, validation, strict=True):
            ids = greedy_ids(model(((x - mean) / std)[None])[0])
            yield row["language"], text, tokenizer.decode(ids, errors="replace")

    return score(predictions())


def learning_rate(step, decay_steps):
    """Cosine decay from 0.002 to 0.0002, then hold the floor."""
    if not decay_steps:
        return 0.002
    progress = min(step / decay_steps, 1.0)
    return 0.0002 + 0.0009 * (1 + math.cos(math.pi * progress))


def validation_key(metrics):
    """Pool edit counts across languages. Break WER ties with CER."""
    return tuple(
        sum(m[f"{unit}_errors"] for m in metrics.values())
        / sum(m[f"{unit}s"] for m in metrics.values())
        for unit in ("word", "character")
    )


def initialize_from(model, tokenizer, path):
    """Reuse our own encoder and align the CTC head by character, not frequency."""
    source = torch.load(path, map_location="cpu", weights_only=True)
    if source["version"] != 1:
        raise ValueError("Unknown CTC checkpoint")
    previous = Tokenizer(source["characters"])
    weights = source["model"]
    for key in ("head.weight", "head.bias"):
        target = model.state_dict()[key].clone()
        target[: tokenizer.start] = weights[key][: previous.start]
        for char in set(previous.characters) & set(tokenizer.characters):
            target[tokenizer.encode(char)[0]] = weights[key][previous.encode(char)[0]]
        weights[key] = target
    model.load_state_dict(weights)


def train(
    examples,
    checkpoint,
    steps=None,
    resume=False,
    *,
    epochs=None,
    batch_size=None,
    validation=None,
    report=None,
    decay_steps=None,
    augment=None,
    initialize=None,
):
    if initialize and resume:
        raise ValueError("Choose initialization or resume")
    legacy = epochs is None
    if legacy:
        if batch_size is not None:
            raise ValueError("Use --batch-size with --epochs")
        epochs = 100 if steps is None else steps
        batch_size = 1
    elif steps is not None:
        raise ValueError("Choose steps or epochs")
    elif batch_size is None:
        batch_size = 4
    if epochs < 1 or batch_size < 1:
        raise ValueError("Expected positive epoch/step count and batch size")
    if decay_steps is not None and decay_steps < 1:
        raise ValueError("Expected positive decay steps")
    if checkpoint.exists() and not resume:
        raise FileExistsError(checkpoint)
    best_path = checkpoint.with_name(checkpoint.stem + ".best" + checkpoint.suffix)
    track = bool(validation) and not legacy
    validation_id = None
    best = best_epoch = None
    if track:
        identity = [
            (r["pcm_sha256"], r["normalized"], r["language"]) for r in validation.rows
        ]
        validation_id = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        if best_path.exists() and not resume:
            raise FileExistsError(best_path)
    tokenizer, mean, std, fingerprint = prepare(examples)
    torch.manual_seed(42)
    model = TinyCTC(tokenizer.size)
    if initialize:
        initialize_from(model, tokenizer, initialize)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002)
    start = step = 0
    schedule = None if legacy else batch_size
    if resume:
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
        if (
            state["version"] != 1
            or state["batch"] != fingerprint
            or state["characters"] != tokenizer.characters
            or state.get("batch_size") != schedule
        ):
            raise ValueError("Incompatible checkpoint, training data or batch size")
        model.load_state_dict(state["model"])
        optimizer.load_state_dict(state["optimizer"])
        mean, std = state["mean"], state["std"]
        step = state["step"]
        start = state.get("epoch", step)
        if augment is not None and augment != state.get("augment", False):
            raise ValueError("Incompatible augmentation setting")
        augment = state.get("augment", False)
        if "validation_id" in state and state["validation_id"] != validation_id:
            raise ValueError("Incompatible validation data")
        if "decay_steps" in state:
            if decay_steps is not None and decay_steps != state["decay_steps"]:
                raise ValueError("Incompatible learning rate schedule")
            decay_steps = state["decay_steps"]
        best, best_epoch = state.get("best"), state.get("best_epoch")
        if track and best_path.exists():
            saved = torch.load(best_path, map_location="cpu", weights_only=True)
            if (
                any(
                    saved.get(k) != state.get(k)
                    for k in (
                        "batch",
                        "batch_size",
                        "validation_id",
                        "decay_steps",
                        "best",
                        "best_epoch",
                    )
                )
                or saved.get("augment", False) != augment
                or saved["epoch"] != best_epoch
            ):
                raise ValueError("Incompatible best checkpoint")
        elif best is not None:
            raise FileNotFoundError(best_path)

    if augment and (legacy or not isinstance(examples, Recordings)):
        raise ValueError("Augmentation requires reviewed labels and --epochs")
    for epoch in range(start + 1, start + epochs + 1):
        # Seed augmentation separately so it never changes the shuffle order.
        rng = np.random.default_rng(42 + epoch) if augment else None
        data = Recordings(examples.root, examples.rows, rng) if augment else examples
        loader = DataLoader(
            data,
            batch_size=batch_size,
            shuffle=not legacy,
            generator=torch.Generator().manual_seed(42 + epoch),
            collate_fn=partial(
                collate, tokenizer=tokenizer, mean=mean, std=std, rng=rng
            ),
        )
        model.train()
        optimizer.zero_grad()
        total = 0.0
        for i, batch in enumerate(loader, 1):
            loss = batch_loss(model, batch)
            total += loss.item() * len(batch[0])
            # Legacy --steps accumulates a single update over the entire set.
            (loss / len(examples) if legacy else loss).backward()
            if legacy and i != len(loader):
                continue
            torch.nn.utils.clip_grad_norm_(
                model.parameters(), 5, error_if_nonfinite=True
            )
            lr = learning_rate(step, decay_steps)
            optimizer.param_groups[0]["lr"] = lr
            optimizer.step()
            optimizer.zero_grad()
            step += 1
        if legacy and epoch != start + epochs:
            continue
        metrics = (
            validate(model, validation, tokenizer, mean, std) if validation else None
        )
        improved = False
        if track:
            key = validation_key(metrics)
            if best is None or key < best:
                best, best_epoch = key, epoch
                improved = True
        state = {
            "version": 1,
            "step": step,
            "epoch": epoch,
            "batch_size": schedule,
            "batch": fingerprint,
            "model": model.state_dict(),
            "optimizer": optimizer.state_dict(),
            "characters": tokenizer.characters,
            "mean": mean,
            "std": std,
            "decay_steps": decay_steps,
            "augment": bool(augment),
            "validation_id": validation_id,
            "best": best,
            "best_epoch": best_epoch,
        }
        if improved:
            save_checkpoint(best_path, state)
        save_checkpoint(checkpoint, state)
        result = {
            "epoch": epoch,
            "steps": step,
            "examples": len(examples),
            "loss": total / len(examples),
            "lr": lr,
        }
        if metrics:
            result["validation"] = metrics
        if track:
            result.update(best_epoch=best_epoch, best_wer=best[0], best_cer=best[1])
        if legacy or not isinstance(examples, Recordings):
            model.eval()
            with torch.inference_mode():
                result["exact"] = sum(
                    greedy_ids(model(((x - mean) / std)[None])[0])
                    == tokenizer.encode(text)
                    for x, text in examples
                )
        if report:
            report(result)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument(
        "--labels", type=Path, help="Reviewed JSONL. Defaults to generated tones."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--steps", type=int, help="Full-dataset updates (default 100)")
    mode.add_argument("--epochs", type=int, help="Shuffled minibatch passes")
    parser.add_argument(
        "--batch-size", type=int, help="Clips per update with --epochs (default 4)"
    )
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--initialize",
        type=Path,
        help="Start a new run from a local TinyCTC checkpoint",
    )
    parser.add_argument(
        "--augment",
        action=argparse.BooleanOptionalAction,
        help="Use training-only speed perturbation and SpecAugment",
    )
    parser.add_argument(
        "--decay-steps", type=int, help="Cosine decay horizon in optimizer updates"
    )
    args = parser.parse_args()
    torch.set_num_threads(1)
    validation = None
    if args.labels:
        rows = []
        examples = reviewed(args.labels, evaluation_rows=rows)
        validation = Recordings(examples.root, rows)
    else:
        examples = list(tones())
    train(
        examples,
        args.checkpoint,
        args.steps,
        args.resume,
        epochs=args.epochs,
        batch_size=args.batch_size,
        validation=validation,
        decay_steps=args.decay_steps,
        augment=args.augment,
        initialize=args.initialize,
        report=lambda result: print(json.dumps(result), flush=True),
    )
