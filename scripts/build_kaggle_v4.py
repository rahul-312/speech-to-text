"""Build a private Kaggle run from the two-hour winner selected in Colab."""

import json

from scripts.build_colab_v4 import ROOT
from scripts.build_colab_v4 import build as colab

INTRO = """
# Hindi V4 · Ten-hour continuation on Kaggle

Keep the notebook and all inputs and outputs private. Attach the selected
two-hour epoch 10 latest.pt as **hindi-2h.pt**. Enable a GPU and Internet.
Grant this notebook access to a fresh read-only HF_TOKEN in Kaggle Secrets.
Only the model file needs to move from Drive. Audio streams into temporary
runtime storage. Review [IndicVoices](https://huggingface.co/datasets/ai4bharat/IndicVoices)
terms before use.

This run verifies the two-hour weights against the training data and replays
held-out speech before expanding to ten hours. Save the entire 10h-live-v1
output directory privately before ending a session. To resume in a new
session attach that saved directory as an additional input alongside
hindi-2h.pt. Unsaved working files may be lost on disconnection.
"""

RUNTIME = """
import json, os, shutil, subprocess, sys, tempfile
from pathlib import Path
import torch

if not torch.cuda.is_available():
    raise RuntimeError("No CUDA GPU assigned. Check the Kaggle accelerator before importing audio.")
print("GPU", torch.cuda.get_device_name(0))
inputs = Path("/kaggle/input")
parents = list(inputs.rglob("hindi-2h.pt"))
if len(parents) != 1:
    raise FileNotFoundError("Attach exactly one private input named hindi-2h.pt")
source_path = parents[0]
parent = torch.load(source_path, map_location="cpu", weights_only=True)
if (parent.get("epoch") != 10 or parent.get("batch_offset", 0)
        or parent.get("lr_scale") != .25 or parent.get("retain_stats") is not False
        or parent.get("diagnostics", {}).get("stop")):
    raise ValueError("Use latest.pt from the selected 2h-scale-0.25-retain-False run")
del parent
output = Path("/kaggle/working/10h-live-v1")
if not output.exists():
    backups = [p.parent for p in inputs.rglob("settings.json")
               if p.parent.name == output.name and (p.parent / "latest.pt").is_file()]
    if len(backups) > 1:
        raise ValueError("Attach only one saved continuation")
    if backups:
        with tempfile.TemporaryDirectory(dir=output.parent) as temp:
            restored = Path(temp) / "restored"
            restored.mkdir()
            for name in ("settings.json", "latest.pt", "latest.best.pt", "metrics.jsonl", "reference.json"):
                if (backups[0] / name).is_file():
                    shutil.copyfile(backups[0] / name, restored / name)
            restored.rename(output)
output.mkdir(exist_ok=True)
print("Resuming" if (output / "latest.pt").exists() else "New continuation", output)
subprocess.run([sys.executable, "-m", "pip", "install", "-q", "datasets", "soundfile", "python-dotenv"], check=True)
"""

DATA = """
from kaggle_secrets import UserSecretsClient
root = Path("/kaggle/temp/indicvoices-hi-v4")
labels = root / "labels.jsonl"
if not root.exists():
    previous = os.environ.get("HF_TOKEN")
    try:
        os.environ["HF_TOKEN"] = UserSecretsClient().get_secret("HF_TOKEN").strip()
        print("Streaming IndicVoices Hindi into temporary storage", flush=True)
        import_corpus(root, train_seconds=36000, validation_seconds=1800, scan=50000)
    finally:
        if previous is None:
            os.environ.pop("HF_TOKEN", None)
        else:
            os.environ["HF_TOKEN"] = previous
        del previous
print((root / "summary.json").read_text())
held = []
training = reviewed(labels, evaluation_rows=held)
validation = Recordings(training.root, held)
groups = curriculum(training)
if "10h" not in groups or not validation:
    raise ValueError("Missing ten-hour training or validation split")
print("Training clips", len(groups["10h"]), "validation clips", len(validation))
"""

CHECK = """
from scripts.hindi_v4_continue import replay, continue_training, validation_key
reference = replay(source_path, groups["2h"], validation, output / "reference.json")
print("Two-hour live metrics", reference["metrics"])
if reference["collapsed"] or max(validation_key(reference["metrics"])) >= 1:
    raise RuntimeError("Check the selected two-hour model and validation data before training")
"""


def build():
    notebook = colab(continuation=True)
    source = next(c for c in notebook["cells"] if c["id"] == "source")
    notebook["cells"] = []
    for name, body in (
        ("intro", INTRO),
        ("runtime", RUNTIME),
        ("source", "".join(source["source"])),
        ("dataset", DATA),
        ("replay", CHECK),
        (
            "train",
            'candidate = continue_training(output, groups["10h"], validation, source_path, reference)',
        ),
    ):
        cell = {"id": name, "metadata": {}, "source": body.strip().splitlines(True)}
        if name == "intro":
            cell["cell_type"] = "markdown"
        else:
            compile(body, name, "exec")
            cell.update(cell_type="code", execution_count=None, outputs=[])
        notebook["cells"].append(cell)
    return notebook


if __name__ == "__main__":
    path = ROOT / "notebooks/kaggle_hindi_v4_10h.ipynb"
    path.write_text(json.dumps(build(), indent=1) + "\n", encoding="utf8")
