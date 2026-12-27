"""Train a streaming Conformer on CPU or CUDA with reviewed speech or tones."""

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
from .model import PRESETS, TinyCTC, greedy_ids, model_config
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


def prepare(examples, progress=None):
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
        if progress:
            progress(len(texts), len(examples))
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


def training_device(requested, amp):
    if requested not in ("auto", "cpu", "cuda"):
        raise ValueError("Expected auto, cpu or cuda")
    if requested == "auto":
        requested = "cuda" if torch.cuda.is_available() else "cpu"
    if requested == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA unavailable. Enable a GPU runtime or use --device cpu.")
    if amp and requested != "cuda":
        raise ValueError("Mixed precision requires CUDA")
    return torch.device(requested), requested == "cuda" and amp is not False


def batch_loss(model, batch, amp=False):
    frames, lengths, targets, target_lengths = batch
    device = model.head.weight.device
    with torch.autocast(device.type, dtype=torch.float16, enabled=amp):
        logits = model(frames.to(device), lengths.to(device)).transpose(0, 1)
    # Keep CTC and log probabilities in float32, length vectors on the CPU.
    return F.ctc_loss(
        logits.float().log_softmax(-1),
        targets.to(device),
        model.output_lengths(lengths),
        target_lengths,
    )


def save_checkpoint(checkpoint, state):
    checkpoint.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=checkpoint.parent) as temp:
        path = Path(temp) / "tiny.pt"
        torch.save(state, path)
        path.replace(checkpoint)


@torch.inference_mode()
def validate(model, validation, tokenizer, mean, std, *, show=0):
    from .evaluation import score

    model.eval()
    frames = {}

    def predictions():
        for i, (row, (x, text)) in enumerate(
            zip(validation.rows, validation, strict=True)
        ):
            logits = model(((x - mean) / std)[None].to(model.head.weight.device))[0]
            counts = frames.setdefault(row["language"], [0, 0, 0.0])
            counts[0] += int((logits.argmax(-1) == 0).sum())
            counts[1] += len(logits)
            counts[2] += float(logits.float().softmax(-1)[:, 0].sum())
            ids = greedy_ids(logits)
            prediction = tokenizer.decode(ids, errors="replace")
            if i < show:
                print("Reference", repr(text), "\nPrediction", repr(prediction))
            yield row["language"], text, prediction

    metrics = score(predictions())
    for lang, (blank, total, mass) in frames.items():
        metrics[lang]["blank_fraction"] = blank / total
        metrics[lang]["blank_probability"] = mass / total
    return metrics


def learning_rate(step, decay_steps, warmup_steps=0):
    """Cosine decay from 0.002 to 0.0002, then hold the floor."""
    if step < warmup_steps:
        return 0.002 * (step + 1) / warmup_steps
    if not decay_steps:
        return 0.002
    progress = min((step - warmup_steps) / (decay_steps - warmup_steps), 1.0)
    return 0.0002 + 0.0009 * (1 + math.cos(math.pi * progress))


def validation_key(metrics):
    """Pool edit counts across languages. Break WER ties with CER."""
    return tuple(
        sum(m[f"{unit}_errors"] for m in metrics.values())
        / sum(m[f"{unit}s"] for m in metrics.values())
        for unit in ("word", "character")
    )


def augmentation_stage(epoch, gradual):
    """Start clean, then add masking, then speed perturbation too."""
    if gradual and epoch <= 2:
        return "clean"
    if gradual and epoch <= 5:
        return "mask"
    return "mask+speed"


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
    return source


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
    device="auto",
    amp=None,
    preset=None,
    dropout=None,
    save_every=0,
    warmup_steps=None,
    initial_blank_bias=None,
    probe_every=0,
    gradual=False,
    live_validation=False,
    patience=0,
    progress=None,
    lr_scale=1.0,
    retain_stats=False,
    monitor=None,
):
    device, amp = training_device(device, amp)
    if not math.isfinite(lr_scale) or lr_scale <= 0:
        raise ValueError("Expected positive finite learning rate scale")
    if probe_every < 0 or (probe_every and not isinstance(examples, Recordings)):
        raise ValueError("Training probes require recordings and a positive interval")
    if save_every < 0 or (save_every and epochs is None):
        raise ValueError("Use a positive --save-every with --epochs")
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
    if patience < 0 or ((live_validation or patience) and not track):
        raise ValueError("Live scoring and early stopping require epoch validation")
    if live_validation and not isinstance(examples, Recordings):
        raise ValueError("Live scoring requires recordings")
    validation_id = None
    best = best_epoch = None
    if track:
        identity = [
            (r["pcm_sha256"], r["normalized"], r["language"]) for r in validation.rows
        ]
        validation_id = hashlib.sha256(json.dumps(identity).encode()).hexdigest()
        if best_path.exists() and not resume:
            raise FileExistsError(best_path)
    state = (
        torch.load(checkpoint, map_location="cpu", weights_only=True) if resume else {}
    )
    saved_config = state.get("architecture", PRESETS["tiny"]) if resume else None
    architecture = model_config(preset, dropout, saved_config)
    tokenizer, mean, std, fingerprint = prepare(
        examples, partial(progress, 0, "features") if progress else None
    )
    torch.manual_seed(42)
    model = TinyCTC(tokenizer.size, **architecture)
    if initial_blank_bias is not None:
        if initialize or resume or not math.isfinite(initial_blank_bias):
            raise ValueError("Use a finite blank bias only on fresh models")
        with torch.no_grad():
            model.head.bias[0] = initial_blank_bias
    if initialize:
        source = initialize_from(model, tokenizer, initialize)
        if retain_stats:
            mean, std = source["mean"], source["std"]
        del source
    elif retain_stats and not resume:
        raise ValueError("Retaining normalization requires an initial checkpoint")
    model.to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.002)
    scaler = torch.amp.GradScaler("cuda", enabled=amp)
    start = step = 0
    schedule = None if legacy else batch_size
    if resume:
        if state.get("retain_stats", False) != retain_stats:
            raise ValueError("Incompatible normalization setting")
        if state.get("lr_scale", 1.0) != lr_scale:
            raise ValueError("Incompatible learning rate scale")
        if (
            state.get("live_validation", False) != live_validation
            or state.get("gradual", False) != gradual
            or state.get("patience", 0) != patience
        ):
            raise ValueError("Incompatible validation, augmentation or patience")
        if (
            state["version"] != 1
            or state["batch"] != fingerprint
            or state["characters"] != tokenizer.characters
            or state.get("batch_size") != schedule
        ):
            raise ValueError("Incompatible checkpoint, training data or batch size")
        model.load_state_dict(state["model"])
        optimizer.load_state_dict(state["optimizer"])
        if amp and state.get("scaler"):
            scaler.load_state_dict(state["scaler"])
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
        # Latest is committed first. If the worker stopped before writing
        # the matching best file, the latest state can reconstruct it.
        recover_best = best_epoch == start and not state.get("batch_offset", 0)
        if track and best_path.exists():
            saved = torch.load(best_path, map_location="cpu", weights_only=True)
            if (
                saved.get("architecture", PRESETS["tiny"]) != architecture
                or any(
                    saved.get(k) != state.get(k)
                    for k in ("batch", "batch_size", "validation_id", "decay_steps")
                )
                or saved.get("live_validation", False) != live_validation
                or saved.get("gradual", False) != gradual
                or saved.get("augment", False) != augment
            ):
                raise ValueError("Incompatible best checkpoint")
            if recover_best and saved["epoch"] < start:
                save_checkpoint(best_path, state)
            elif saved["epoch"] != best_epoch or saved.get("best") != best:
                raise ValueError("Incompatible best checkpoint")
            del saved
        elif recover_best:
            save_checkpoint(best_path, state)
        elif best is not None:
            raise FileNotFoundError(best_path)

    if gradual and not augment:
        raise ValueError("Gradual augmentation requires augment=True")
    if augment and (legacy or not isinstance(examples, Recordings)):
        raise ValueError("Augmentation requires reviewed labels and --epochs")

    saved_warmup = state.get("warmup_steps", 0)
    if warmup_steps is None:
        warmup_steps = saved_warmup
    if resume and saved_warmup != warmup_steps:
        raise ValueError("Incompatible warmup")
    if warmup_steps < 0 or (decay_steps and warmup_steps >= decay_steps):
        raise ValueError("Warmup must be nonnegative and shorter than decay horizon")

    if live_validation:
        from .beam import fit_context
        from .live import replay_validation

        contexts = fit_context(r["normalized"] for r in examples.rows)
    stale = state.get("stale_epochs", 0)
    diagnostics = state.get("diagnostics", {})
    if diagnostics.get("stop"):
        raise ValueError("Diagnostic stop already reached")
    if patience and stale >= patience:
        raise ValueError("Early stopping already reached")

    def snapshot(completed, offset=0, running_loss=0.0):
        return {
            "version": 1,
            "step": step,
            "epoch": completed,
            "batch_offset": offset,
            "running_loss": running_loss,
            "skipped_updates": skipped if offset else 0,
            "batch_size": schedule,
            "batch": fingerprint,
            "architecture": architecture,
            "model": model.state_dict(),
            "optimizer": optimizer.state_dict(),
            "scaler": scaler.state_dict(),
            "characters": tokenizer.characters,
            "mean": mean,
            "std": std,
            "decay_steps": decay_steps,
            "warmup_steps": warmup_steps,
            "lr_scale": lr_scale,
            "retain_stats": retain_stats,
            "diagnostics": diagnostics,
            "augment": bool(augment),
            "gradual": gradual,
            "live_validation": live_validation,
            "patience": patience,
            "stale_epochs": stale,
            "validation_id": validation_id,
            "best": best,
            "best_epoch": best_epoch,
        }

    offset = state.get("batch_offset", 0)
    total = state.get("running_loss", 0.0)
    skipped = state.get("skipped_updates", 0)
    del state
    for epoch in range(start + 1, start + epochs + 1):
        if device.type == "cuda":
            torch.cuda.reset_peak_memory_stats(device)
        # Seed augmentation separately so it never changes the shuffle order.
        stage = augmentation_stage(epoch, gradual) if augment else "clean"
        rng = np.random.default_rng(42 + epoch) if stage != "clean" else None
        data = (
            Recordings(examples.root, examples.rows, rng)
            if stage == "mask+speed"
            else examples
        )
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
        for i, batch in enumerate(loader, 1):
            # Replay the input pipeline to advance augmentation and shuffle state.
            if i <= offset:
                continue
            if architecture["dropout"]:
                torch.manual_seed(42 + (epoch - 1) * len(loader) + i)
            loss = batch_loss(model, batch, amp)
            value = loss.item()
            if not math.isfinite(value):
                raise FloatingPointError(
                    "Non-finite CTC loss. Retry in full precision."
                )
            total += value * len(batch[0])
            # Legacy --steps accumulates a single update over the entire set.
            scaler.scale(loss / len(examples) if legacy else loss).backward()
            if legacy and i != len(loader):
                continue
            scaler.unscale_(optimizer)
            grad_norm = torch.nn.utils.clip_grad_norm_(
                model.parameters(), 5, error_if_nonfinite=not amp
            )
            lr = lr_scale * learning_rate(step, decay_steps, warmup_steps)
            optimizer.param_groups[0]["lr"] = lr
            scale = scaler.get_scale()
            scaler.step(optimizer)
            scaler.update()
            optimizer.zero_grad()
            if scaler.get_scale() < scale:
                skipped += 1
            else:
                step += 1
            if save_every and i % save_every == 0 and i < len(loader):
                save_checkpoint(checkpoint, snapshot(epoch - 1, i, total))
            if progress:
                progress(
                    epoch,
                    "train",
                    i,
                    len(loader),
                    total / min(i * batch_size, len(data)),
                )
        if legacy and epoch != start + epochs:
            total = 0.0
            continue
        metrics = (
            validate(model, validation, tokenizer, mean, std) if validation else None
        )
        greedy = metrics
        if live_validation:
            with tempfile.TemporaryDirectory() as tmp:
                candidate = Path(tmp) / "live.pt"
                payload = snapshot(epoch)
                payload.pop("optimizer")
                payload["contexts"] = contexts
                save_checkpoint(candidate, payload)
                metrics = replay_validation(
                    candidate,
                    validation.root,
                    validation.rows,
                    partial(progress, epoch, "live") if progress else None,
                )
        improved = False
        if track:
            key = validation_key(metrics)
            if step and key[1] < 1 and (best is None or key < best):
                best, best_epoch = key, epoch
                improved = True
            stale = 0 if improved else stale + 1
        if monitor:
            diagnostics = monitor(
                epoch, model, tokenizer, mean, std, metrics, diagnostics
            )
        state = snapshot(epoch)
        if live_validation:
            state["live_metrics"] = metrics
        save_checkpoint(checkpoint, state)
        if improved:
            save_checkpoint(best_path, state)
        result = {
            "epoch": epoch,
            "steps": step,
            "examples": len(examples),
            "loss": total / len(examples),
            "lr": lr,
            "device": device.type,
            "amp": amp,
            "skipped_updates": skipped,
            "augmentation": stage,
            "stale_epochs": stale,
            "early_stop": bool(patience and stale >= patience),
            "architecture": architecture,
            "parameters": sum(p.numel() for p in model.parameters()),
        }
        if device.type == "cuda":
            result["peak_allocated_mib"] = (
                torch.cuda.max_memory_allocated(device) / 2**20
            )
            result["peak_reserved_mib"] = torch.cuda.max_memory_reserved(device) / 2**20
        if metrics:
            result["validation"] = metrics
        if diagnostics:
            result["diagnostics"] = diagnostics
        if live_validation:
            result["greedy"] = greedy
        if probe_every and epoch % probe_every == 0:
            result["training"] = validate(model, examples, tokenizer, mean, std)
            result["last_grad_norm"] = float(grad_norm)
        if track and best is not None:
            result.update(best_epoch=best_epoch, best_wer=best[0], best_cer=best[1])
        if legacy or not isinstance(examples, Recordings):
            model.eval()
            with torch.inference_mode():
                result["exact"] = sum(
                    greedy_ids(model(((x - mean) / std)[None].to(device))[0])
                    == tokenizer.encode(text)
                    for x, text in examples
                )
        if report:
            report(result)
        if result["early_stop"] or diagnostics.get("stop"):
            break
        total = 0.0
        offset = 0
        skipped = 0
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
    parser.add_argument("--device", choices=["auto", "cpu", "cuda"], default="auto")
    parser.add_argument(
        "--amp",
        action=argparse.BooleanOptionalAction,
        help="CUDA FP16 autocast and loss scaling (default on CUDA)",
    )
    parser.add_argument("--preset", choices=PRESETS, help="Model size (default tiny)")
    parser.add_argument(
        "--dropout", type=float, help="Override residual dropout probability"
    )
    parser.add_argument(
        "--save-every", type=int, default=0, help="Also checkpoint every N minibatches"
    )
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
        device=args.device,
        amp=args.amp,
        preset=args.preset,
        dropout=args.dropout,
        save_every=args.save_every,
        report=lambda result: print(json.dumps(result), flush=True),
    )
