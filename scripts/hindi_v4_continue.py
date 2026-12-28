"""Resume the completed two-hour experiment using full live validation."""

import hashlib
import json
import math
import tempfile
import time
from pathlib import Path

from scripts.hindi_v4 import load, monitor_for
from speech_engine.beam import fit_context
from speech_engine.live import replay_validation
from speech_engine.training import prepare, save_checkpoint, train, validation_key


def identity(data):
    rows = [(r["pcm_sha256"], r["normalized"], r["language"]) for r in data.rows]
    return hashlib.sha256(json.dumps(rows).encode()).hexdigest()


def write_json(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, indent=2), encoding="utf8")
    tmp.replace(path)


def bundle(state, data, output):
    payload = {k: v for k, v in state.items() if k not in ("optimizer", "scaler")}
    payload["contexts"] = fit_context(r["normalized"] for r in data.rows)
    save_checkpoint(output, payload)


def replay(path, data, held, cache):
    """Reuse scores only for identical weights, ordered training and validation inputs."""
    key = {
        "weights": hashlib.sha256(path.read_bytes()).hexdigest(),
        "training": identity(data),
        "validation": identity(held),
    }
    if cache.exists():
        record = json.loads(cache.read_text())
        if record["key"] == key:
            return record
    state = load(path)
    if state.get("batch_offset") or not state["step"]:
        raise ValueError(f"Expected a completed epoch in {path}")
    print("Checking training fingerprint for", path, flush=True)
    tokenizer, _, _, fingerprint = prepare(data)
    if state["batch"] != fingerprint or state["characters"] != tokenizer.characters:
        raise ValueError(f"Training data changed for {path}")

    def progress(i, total):
        if i == 1 or i % 25 == 0 or i == total:
            print(cache.stem, "live replay", i, "/", total, flush=True)

    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "candidate.pt"
        bundle(state, data, candidate)
        metrics = replay_validation(candidate, held.root, held.rows, progress)
    record = {
        "key": key,
        "epoch": state["epoch"],
        "metrics": metrics,
        "collapsed": bool(state.get("diagnostics", {}).get("stop")),
    }
    write_json(cache, record)
    return record


def eligible(record, baseline):
    """Prefer lower live WER with CER as tiebreaker, excluding collapsed runs."""
    key = validation_key(record["metrics"])
    return (
        not record["collapsed"]
        and max(key) < 1
        and key < validation_key(baseline["metrics"])
    )


def compare(folder, baseline, two_hours, groups, held):
    folder.mkdir(parents=True, exist_ok=True)
    reference = replay(baseline, groups["30m"], held, folder / "baseline.json")
    print("30m", reference["metrics"], flush=True)
    choices = []
    for name in ("latest.best.pt", "latest.pt"):
        path = two_hours / name
        if not path.exists():
            print("Missing", path)
            continue
        record = replay(path, groups["2h"], held, folder / f"{name}.json")
        print("2h", name, "epoch", record["epoch"], record["metrics"], flush=True)
        if eligible(record, reference):
            choices.append((validation_key(record["metrics"]), path, record))
    if not choices:
        raise RuntimeError(
            "No eligible two-hour checkpoint improved on 30 minutes. Training paused."
        )
    _, source, record = min(choices)
    print("Starting weights", source, "epoch", record["epoch"], flush=True)
    return source, record


def continue_training(
    folder,
    data,
    held,
    source,
    reference,
    *,
    epochs=30,
    patience=5,
    device="cuda",
    preset="small",
):
    """Train in a separate directory. Never resume against a different parent."""
    folder.mkdir(parents=True, exist_ok=True)
    latest, best = folder / "latest.pt", folder / "latest.best.pt"
    parent = load(source)
    config = {
        "weights": hashlib.sha256(source.read_bytes()).hexdigest(),
        "validation": identity(held),
        "training": identity(data),
        "epochs": epochs,
        "patience": patience,
        "preset": preset,
    }
    if any(reference["key"][k] != config[k] for k in ("weights", "validation")):
        raise ValueError("Source or validation changed after comparison")
    settings = folder / "settings.json"
    if settings.exists():
        if json.loads(settings.read_text()) != config:
            raise ValueError("Run settings changed. Use a new output directory.")
    elif latest.exists() or best.exists():
        raise ValueError("Cannot establish checkpoint lineage without settings.json")
    else:
        write_json(settings, config)
    timers = {}

    def progress(epoch, phase, i, total, loss=None):
        now = time.monotonic()
        start, first = timers.setdefault((epoch, phase), (now, i))
        if i not in (first, total) and i % (25 if phase == "live" else 100):
            return
        rate = (i - first) / max(now - start, 1e-6)
        eta = (
            f"{rate:.2f}/s, phase ETA {(total - i) / rate / 60:.1f} min" if rate else ""
        )
        print(
            f"Epoch {epoch}/{epochs}",
            phase,
            f"{i}/{total}",
            eta,
            f"loss {loss:.3f}" if loss is not None else "",
            flush=True,
        )

    def report(r):
        with (folder / "metrics.jsonl").open("a", encoding="utf8") as f:
            print(json.dumps(r), file=f)
        m = r["validation"]["hi"]
        print(
            "Epoch",
            r["epoch"],
            f"live WER {m['wer']:.2%} CER {m['cer']:.2%}",
            "exact",
            m["exact"],
            "/",
            m["clips"],
            "empty",
            m["empty_predictions"],
            "best epoch",
            r.get("best_epoch"),
            "stale",
            r["stale_epochs"],
            "/",
            patience,
            "collapse streak",
            r["diagnostics"]["streak"],
            flush=True,
        )

    def stopped(state):
        return state["stale_epochs"] >= patience or state["diagnostics"].get("stop")

    done = 0
    resume = latest.exists()
    finished = False
    if resume:
        state = load(latest)
        done = state["epoch"]
        finished = stopped(state)
        print("Recovered epochs", done, "batch offset", state["batch_offset"])
        # The worker may have disconnected between saving latest and best.
        if (
            state["best_epoch"] == done
            and not state["batch_offset"]
            and (not best.exists() or load(best)["epoch"] < done)
        ):
            save_checkpoint(best, state)
    if done < epochs and not finished:
        horizon = math.ceil(len(data) / 4) * epochs
        train(
            data,
            latest,
            epochs=epochs - done,
            resume=resume,
            initialize=None if resume else source,
            preset=preset,
            device=device,
            batch_size=4,
            amp=False,
            dropout=0.0,
            augment=False,
            lr_scale=parent["lr_scale"],
            retain_stats=parent["retain_stats"],
            decay_steps=horizon,
            warmup_steps=min(500, horizon // 10),
            save_every=100,
            validation=held,
            live_validation=True,
            patience=patience,
            monitor=monitor_for(data),
            progress=progress,
            report=report,
        )
    state = load(latest)
    print(
        "Stopped at epoch",
        state["epoch"],
        "collapse"
        if state["diagnostics"].get("stop")
        else "early stopping"
        if stopped(state)
        else "epoch budget reached",
    )
    if state["best_epoch"] is None:
        print("No usable ten-hour checkpoint.")
        return None
    selected = load(best)
    if (
        selected["epoch"] != state["best_epoch"]
        or selected["batch"] != state["batch"]
        or selected["validation_id"] != config["validation"]
    ):
        raise ValueError("Incompatible ten-hour best checkpoint")
    record = {
        "metrics": selected["live_metrics"],
        "collapsed": selected["diagnostics"]["stop"],
    }
    print("Best live epoch", selected["epoch"], record["metrics"])
    if not eligible(record, reference):
        print("No qualifying improvement over two hours. Skipping export.")
        return None
    output = folder / f"recognizer-epoch-{selected['epoch']}.pt"
    if not output.exists():
        bundle(selected, data, output)
    print("Candidate for independent testing", output)
    return output
