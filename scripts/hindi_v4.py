"""Controlled Hindi CTC transitions. Keep the reference speakers fixed across stages."""

import hashlib
import json
import math
from collections import Counter

import torch

from speech_engine.model import TinyCTC
from speech_engine.tokenizer import Tokenizer
from speech_engine.training import (
    Recordings,
    initialize_from,
    prepare,
    required_steps,
    train,
    validate,
)


def load(path):
    return torch.load(path, map_location="cpu", weights_only=True)


def curriculum(data):
    # Reconstruct V3's exact four-speaker warm start, including ordering.
    seed = {}
    for row in sorted(data.rows, key=lambda r: r["duration_s"]):
        if 5 <= row["duration_s"] <= 9:
            seed.setdefault(row["speaker"], row)
        if len(seed) == 4:
            break
    if len(seed) != 4 or len(data) < 128:
        raise ValueError("Need four warm-start speakers and at least 128 clips")
    ordered = list(seed.values())
    used = {r["pcm_sha256"] for r in ordered}
    counts = Counter(seed.keys())
    ranked = []
    for i, row in enumerate(data.rows):
        if row["pcm_sha256"] not in used:
            ranked.append((counts[row["speaker"]], i, row))
            counts[row["speaker"]] += 1
    ordered.extend(row for _, _, row in sorted(ranked))
    groups = {str(n): Recordings(data.root, ordered[:n]) for n in (4, 32, 128)}
    seconds = 0
    last_size = 128
    for i, row in enumerate(ordered, 1):
        seconds += row["duration_s"]
        for name, limit in (("30m", 1800), ("2h", 7200), ("10h", 36000)):
            if name not in groups and seconds >= limit - 1e-6 and i > last_size:
                groups[name] = Recordings(data.root, ordered[:i])
                last_size = i
    return groups


def alignment_check(data):
    """Check CTC feasibility and flag dense labels for human listening review."""
    rows = []
    for row, (frames, text) in zip(data.rows, data, strict=True):
        available = TinyCTC.output_lengths(len(frames))
        needed = required_steps(text)
        if needed > available:
            raise ValueError(f"Insufficient CTC steps in {row['path']}")
        rows.append((needed / available, row["path"], text))
    rows.sort(reverse=True)
    print(
        "Clips checked",
        len(rows),
        "highest required frame fraction",
        round(rows[0][0], 3),
    )
    return rows[:3]


def summary(name, m):
    print(
        f"{name}  CER {m['cer']:.2%}  WER {m['wer']:.2%}  "
        f"blank argmax {m['blank_fraction']:.2%}  mean P(blank) {m['blank_probability']:.2%}  "
        f"exact {m['exact']}/{m['clips']}  empty {m['empty_predictions']}",
        flush=True,
    )


def before_updates(path, data):
    """Measure the isolated vocabulary and feature normalization changes."""
    state = load(path)
    tokenizer, mean, std, _ = prepare(data)
    torch.manual_seed(42)
    model = TinyCTC(tokenizer.size, **state.get("architecture", {}))
    initialize_from(model, tokenizer, path)
    original = Recordings(data.root, data.rows[:4])
    for name, center, scale in (
        ("Expanded vocabulary, previous normalization", state["mean"], state["std"]),
        ("Expanded vocabulary, new normalization", mean, std),
    ):
        summary(name, validate(model, original, tokenizer, center, scale)["hi"])


def diagnose(path, probes, show=1):
    state = load(path)
    model = TinyCTC.from_checkpoint(state)
    tokenizer = Tokenizer(state["characters"])
    print(path.name, "epoch", state["epoch"])
    result = {}
    for name, data in probes.items():
        m = validate(model, data, tokenizer, state["mean"], state["std"], show=show)[
            "hi"
        ]
        summary(name, m)
        result[name] = m
    return result


def monitor_for(data):
    seed = Recordings(data.root, data.rows[:4])
    # Include newly added clips even on the larger stages.
    stride = max(1, len(data) // 32)
    sample = Recordings(data.root, data.rows[::-stride][:32])

    def check(epoch, model, tokenizer, mean, std, metrics, previous):
        familiar, current = [
            validate(model, group, tokenizer, mean, std)["hi"]
            for group in (seed, sample)
        ]
        collapsed = current["blank_fraction"] >= 0.99 and current["cer"] >= 0.95
        streak = previous.get("streak", 0) + 1 if collapsed else 0
        return {
            "original": familiar,
            "sample": current,
            "streak": streak,
            "stop": streak >= 3,
            "held": metrics["hi"],
        }

    return check


def transition(
    folder,
    data,
    held,
    source,
    scale,
    epochs,
    *,
    device="cuda",
    preset="small",
    retain_stats=False,
    progress=None,
):
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "latest.pt"
    batches = math.ceil(len(data) / 4)
    horizon = batches * epochs
    identity = {
        "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        "held": [[r["pcm_sha256"], r["normalized"]] for r in held.rows],
        "retain_stats": retain_stats,
        "preset": preset,
        "scale": scale,
        "epochs": epochs,
    }
    config = folder / "settings.json"
    if config.exists() and json.loads(config.read_text()) != identity:
        raise ValueError(
            "Changed run settings or source checkpoint. Use a fresh directory."
        )
    if not config.exists():
        config.write_text(json.dumps(identity), encoding="utf8")
    done = 0
    if path.exists():
        state = load(path)
        done = state["epoch"]
        if state["lr_scale"] != scale or state["decay_steps"] != horizon:
            raise ValueError("Changed experiment settings. Choose a new run directory.")
        if state["diagnostics"].get("stop") or done == epochs:
            if state["batch"] != prepare(data)[3]:
                raise ValueError("Changed training data")
            return path

    def report(r):
        with (folder / "metrics.jsonl").open("a", encoding="utf8") as log:
            print(json.dumps(r), file=log)
        d = r["diagnostics"]
        print(
            folder.name, "epoch", r["epoch"], "loss", round(r["loss"], 4), "lr", r["lr"]
        )
        for name in ("original", "sample", "held"):
            summary(name, d[name])
        if d["stop"]:
            print("Stopped after three consecutive near-blank training probes.")

    train(
        data,
        path,
        epochs=epochs - done,
        batch_size=4,
        resume=path.exists(),
        initialize=None if path.exists() else source,
        device=device,
        preset=preset,
        dropout=0.0,
        amp=False,
        augment=False,
        lr_scale=scale,
        retain_stats=retain_stats,
        warmup_steps=min(50, horizon // 10),
        decay_steps=horizon,
        save_every=100,
        validation=held,
        monitor=monitor_for(data),
        report=report,
        progress=progress,
    )
    return path


def promote(paths):
    candidates = []
    for path in paths:
        d = load(path)["diagnostics"]
        if (
            not d["stop"]
            and d["sample"]["cer"] <= 0.50
            and d["original"]["cer"] <= 0.50
        ):
            candidates.append((d["held"]["cer"], d["held"]["wer"], path))
    if not candidates:
        print(
            "Paused. No final checkpoint reached 50% CER or lower on both training probes."
        )
        return None
    return min(candidates)[2]
