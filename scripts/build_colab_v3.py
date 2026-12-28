"""Build the self-contained V3 notebook from an explicit source allowlist."""

import json

from scripts.package_training import FILES, ROOT


def build(extra_modules=(), *, cpu_replay=False):
    modules = {"scripts/__init__.py": ""}
    names = ["speech_engine/" + name for name in FILES]
    names.extend(
        f"scripts/{name}.py"
        for name in (
            "indicvoices_corpus",
            "indicvoices_pilot",
            "stage_indicvoices",
            "listening_review",
            "export_local",
        )
    )
    for name in [*names, *extra_modules]:
        modules[name] = (ROOT / name).read_text("utf8")
    cells = []

    def cell(name, source, markdown=False):
        item = {"id": name, "metadata": {}, "source": source.strip().splitlines(True)}
        if markdown:
            item.update(cell_type="markdown")
        else:
            compile(source, name, "exec")
            item.update(cell_type="code", outputs=[], execution_count=None)
        cells.append(item)

    cell(
        "intro",
        """
# Hindi V3 · 10 hours on a Colab GPU

Use a fresh T4 runtime. Enable notebook access to a read-only HF_TOKEN in
Secrets for [IndicVoices](https://huggingface.co/datasets/ai4bharat/IndicVoices).
Review the dataset terms and [participant consent](https://arxiv.org/abs/2403.01926).
Run all cells and approve Drive access for private checkpoints. If Secrets is
unavailable, enter the token in the hidden prompt below the dataset cell.

Audio stays in temporary runtime storage. A replacement runtime streams it again.
Resume with the same settings and Drive folder. V1 and V2 remain separate.
The first stage checks four training speakers. The second trains up to 30 epochs
and ranks candidates by live word error, breaking ties by character error.
Validation uses different speakers. Its 30-minute sample differs from V2's
three-minute sample, so the percentages are not directly comparable.
""",
        True,
    )
    accelerator = (
        'print(torch.cuda.get_device_name() if torch.cuda.is_available() else "CPU replay available. Select a GPU before training.")'
        if cpu_replay
        else """if not torch.cuda.is_available():
    raise RuntimeError("Select a GPU runtime and reconnect")
print(torch.cuda.get_device_name())"""
    )
    cell(
        "runtime",
        """
import sys, subprocess, os, json, tempfile, math, time
from pathlib import Path
from getpass import getpass
import torch
from google.colab import drive, userdata

RUN = "real-hi-v3"
EPOCHS, BATCH, PATIENCE = 30, 4, 5
ACCELERATOR_CHECK
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "datasets", "soundfile", "python-dotenv"], check=True)
drive.mount("/content/drive", timeout_ms=300000)
run = Path("/content/drive/MyDrive/local-asr-checkpoints") / RUN
run.mkdir(parents=True, exist_ok=True)
latest, best = run / "latest.pt", run / "latest.best.pt"
print("Private checkpoint folder", run)
""".replace("ACCELERATOR_CHECK", accelerator),
    )
    cell(
        "source",
        """# @title Load bundled V3 source
source = Path(tempfile.mkdtemp(prefix="asr-v3-"))
modules = MODULES
for name, body in modules.items():
    path = source / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf8")
sys.path.insert(0, str(source))
from scripts.indicvoices_corpus import import_corpus
from scripts.export_local import export
from speech_engine.training import Recordings, reviewed, train, save_checkpoint
from speech_engine.model import TinyCTC
from speech_engine.training import validate
from speech_engine.tokenizer import Tokenizer
torch.set_num_threads(1)
""".replace("MODULES", json.dumps(modules)),
    )
    cell(
        "dataset",
        """
root = Path("/content/asr-data") / RUN
labels = root / "labels.jsonl"
if not root.exists():
    print("Reading HF_TOKEN from Colab Secrets...", flush=True)
    try:
        token = userdata.get("HF_TOKEN")
    except (userdata.SecretNotFoundError, userdata.NotebookAccessError, userdata.TimeoutException):
        token = None
    if not isinstance(token, str) or not token.strip():
        token = getpass("Waiting for Hugging Face read token. Paste here and press Enter: ")
    if not isinstance(token, str) or not token.strip():
        del token
        raise ValueError("No token received. Rerun this cell and enter a read token at the hidden prompt.")
    os.environ["HF_TOKEN"] = token.strip()
    del token
    try:
        print("Streaming Hindi audio into the runtime", flush=True)
        import_corpus(root, train_seconds=36000, validation_seconds=1800, scan=50000)
    finally:
        os.environ.pop("HF_TOKEN", None)
print((root / "summary.json").read_text())
held = []
training = reviewed(labels, evaluation_rows=held)
validation = Recordings(training.root, held)
if not training or not validation:
    raise ValueError("Both splits are required")
""",
    )
    cell(
        "warmup",
        """
seed = run / "four-clips.pt"
def load(path):
    return torch.load(path, map_location="cpu", weights_only=True)

def warm_start():
    speakers = {}
    for row in sorted(training.rows, key=lambda r: r["duration_s"]):
        if 5 <= row["duration_s"] <= 9:
            speakers.setdefault(row["speaker"], row)
        if len(speakers) == 4:
            break
    if len(speakers) != 4:
        raise ValueError("Need four different training speakers with 5–9 second clips")
    subset = Recordings(training.root, list(speakers.values()))
    def report(r):
        if "training" in r:
            m = r["training"]["hi"]
            print("Warm start", r["steps"], "/ 300", "CER", format(m["cer"], ".2%"),
                  "blank frames", format(m["blank_fraction"], ".2%"), flush=True)
            save_checkpoint(seed, load(local))
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(tmp) / "probe.pt"
        done = 0
        if seed.exists():
            saved = load(seed)
            done = saved["epoch"]
            save_checkpoint(local, saved)
        if done < 300:
            train(subset, local, epochs=300-done, batch_size=4, resume=bool(done),
                  preset="small", dropout=0.0, device="cuda", amp=False,
                  initial_blank_bias=None if done else -2, warmup_steps=60,
                  decay_steps=300, probe_every=50, report=report)
    saved = load(seed)
    m = validate(TinyCTC.from_checkpoint(saved), subset, Tokenizer(saved["characters"]),
                 saved["mean"], saved["std"])["hi"]
    print("Four familiar clips", m)
    if m["empty_predictions"] or m["cer"] > .10:
        raise RuntimeError("Warm start failed. Inspect the four-clip results before scaling.")
if not latest.exists():
    warm_start()
""",
    )
    cell("train", TRAIN)
    cell("results", RESULTS)
    cell("export", EXPORT)
    return {
        "nbformat": 4,
        "nbformat_minor": 5,
        "cells": cells,
        "metadata": {
            "accelerator": "GPU",
            "kernelspec": {
                "display_name": "Python 3",
                "name": "python3",
                "language": "python",
            },
        },
    }


TRAIN = """
timers = {}
def progress(epoch, phase, i, total, loss=None):
    now = time.monotonic()
    first, start = timers.setdefault((epoch, phase), (i, now))
    interval = {"features": 250, "train": 50, "live": 10}[phase]
    if i != first and i != total and i % interval:
        return
    rate = (i - first) / max(now-start, 1e-6)
    unit = "batches" if phase == "train" else "clips"
    eta = f"{rate:.2f} {unit}/s, phase ETA {(total-i)/rate/60:.1f} min" if rate else "measuring speed"
    detail = f"loss {loss:.3f}" if loss is not None else ""
    heading = f"Epoch {epoch}/{EPOCHS}" if epoch else "Preparing"
    print(f"{heading} {phase} {i}/{total} {detail} {eta}", flush=True)

def report(r):
    with (run / "metrics.jsonl").open("a") as log:
        print(json.dumps(r), file=log)
    m = r["validation"]["hi"]
    print("Live WER", format(m["wer"], ".2%"), "CER", format(m["cer"], ".2%"),
          "exact", m["exact"], "/", m["clips"], "greedy blank frames",
          format(r["greedy"]["hi"]["blank_fraction"], ".2%"),
          "best epoch", r.get("best_epoch"), "stale", r["stale_epochs"], "/", PATIENCE,
          "augmentation", r["augmentation"], "skipped updates", r["skipped_updates"], flush=True)

completed = stale = 0
if latest.exists():
    saved = load(latest)
    completed, stale = saved["epoch"], saved["stale_epochs"]
    print("Recovered epochs", completed, "batches in next epoch", saved["batch_offset"])
    if saved["best_epoch"] == completed and not saved["batch_offset"]:
        if not best.exists() or load(best)["epoch"] < completed:
            save_checkpoint(best, saved)
    del saved
if completed < EPOCHS and stale < PATIENCE:
    print("Preparing clean training statistics and character model...", flush=True)
    horizon = math.ceil(len(training)/BATCH) * EPOCHS
    result = train(training, latest, resume=latest.exists(), epochs=EPOCHS-completed,
                   initialize=None if latest.exists() else seed, batch_size=BATCH,
                   device="cuda", amp=False, preset="small", augment=True, gradual=True,
                   warmup_steps=min(500, horizon//10), decay_steps=horizon, save_every=100,
                   validation=validation, live_validation=True, patience=PATIENCE,
                   report=report, progress=progress)
    stale = result["stale_epochs"]
print("Early stopping" if stale >= PATIENCE else "Reached epoch limit")
"""

RESULTS = """
from matplotlib import pyplot as plt
history = {}
logfile = run / "metrics.jsonl"
if logfile.exists():
    for line in logfile.read_text().splitlines():
        r = json.loads(line)
        history[r["epoch"]] = r["validation"]["hi"]
if history:
    for key in ("wer", "cer"):
        plt.plot(sorted(history), [100*history[e][key] for e in sorted(history)], marker=".", label=key.upper())
    plt.xlabel("Epoch")
    plt.ylabel("Live validation error (%)")
    plt.legend()
    plt.show()
"""

EXPORT = """
if not best.exists() or max(load(best)["best"]) >= 1:
    print("No live checkpoint beat empty predictions on both metrics. Skipping export.")
else:
    selected = load(best)
    print("Selected live results", selected["live_metrics"])
    bundle = run / f"recognizer-epoch-{selected['epoch']}.pt"
    if not bundle.exists():
        print("Verifying candidate through live replay...", flush=True)
        print(export(best, labels, bundle))
    print("Candidate only. Keep the current app model until independently tested.", bundle)
"""

if __name__ == "__main__":
    path = ROOT / "notebooks/colab_hindi_v3.ipynb"
    path.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf8")
