"""Build the controlled Hindi transition notebook with V3-compatible input data."""

import json

from scripts.build_colab_v3 import ROOT
from scripts.build_colab_v3 import build as base


def build(continuation=False):
    modules = ["scripts/hindi_v4.py"]
    if continuation:
        modules.append("scripts/hindi_v4_continue.py")
    notebook = base(modules, cpu_replay=continuation)
    old = {cell["id"]: "".join(cell["source"]) for cell in notebook["cells"]}
    cells = notebook["cells"] = []

    def add(name, body):
        item = {"id": name, "metadata": {}, "source": body.strip().splitlines(True)}
        if name == "intro":
            item["cell_type"] = "markdown"
        else:
            compile(body, name, "exec")
            item.update(cell_type="code", outputs=[], execution_count=None)
        cells.append(item)

    add(
        "intro",
        CONTINUE_INTRO
        if continuation
        else """
# Hindi V4 · When does the model forget?

Use the Google account that owns the V3 checkpoints. Enable the HF_TOKEN read
secret for [IndicVoices](https://huggingface.co/datasets/ai4bharat/IndicVoices)
and choose a GPU. Run all cells. Audio is reused if present, or streamed again
to temporary runtime storage. V3 weights are read only. V4 results stay in
MyDrive/local-asr-checkpoints/real-hi-v4.

First compare V3 warmup, best and final on the same recordings. Keep notebook
outputs private because examples include transcripts and audio. The 32-clip
experiment compares peak learning rates 0.002 and 0.0005. A third run keeps
the warm-start normalization at 0.0005. All three use identical initial
weights and data order with dropout and augmentation off. The default limit
is 128 clips. Increase MAX_STAGE only after reviewing the smaller stages.
The selection sample is a development set. No model is installed in the app.
""",
    )
    runtime = (
        old["runtime"]
        .replace('"real-hi-v3"', '"real-hi-v4"')
        .replace(
            "EPOCHS, BATCH, PATIENCE = 30, 4, 5",
            "" if continuation else 'MAX_STAGE = "128"  # 32, 128, 30m, 2h',
        )
    )
    add(
        "runtime",
        runtime
        + (
            CONTINUE_SETUP
            if continuation
            else """
v3 = run.parent / "real-hi-v3"
seed = v3 / "four-clips.pt"
if not seed.exists():
    raise FileNotFoundError("Expected V3 four-clips.pt in " + str(v3))
"""
        ),
    )
    add(
        "source",
        old["source"]
        .replace("Load bundled V3", "Load bundled V4")
        .replace(
            "sys.path.insert(0, str(source))",
            """sys.path.insert(0, str(source))
for filename in modules:
    if filename.endswith(".py"):
        sys.modules.pop(filename[:-3].replace("/", ".").removesuffix(".__init__"), None)""",
        )
        + """
from scripts.hindi_v4 import (alignment_check, before_updates, curriculum, diagnose,
                              load, prepare, promote, transition)
""",
    )
    add(
        "dataset",
        old["dataset"].replace(
            'Path("/content/asr-data") / RUN', 'Path("/content/asr-data/real-hi-v3")'
        ),
    )
    if continuation:
        add("compare", CONTINUE_SETUP + COMPARE)
        add("train", CONTINUE_TRAIN)
        return notebook
    add("baseline", BASELINE)
    add("alignment", ALIGNMENT)
    add("stages", STAGES)
    return notebook


BASELINE = """
groups = curriculum(training)
if MAX_STAGE == "10h":
    raise ValueError("Use colab_hindi_v4_10h.ipynb for live checkpoint selection.")
if MAX_STAGE not in groups:
    raise ValueError("Choose a stage available in this corpus.")
if prepare(groups["4"])[3] != load(seed)["batch"]:
    raise ValueError("The four recordings do not match the V3 warm start.")
dev = Recordings(validation.root, validation.rows[:16])
probes = {"original": groups["4"], "training": groups["32"], "held": dev}
for checkpoint in (seed, v3 / "latest.best.pt", v3 / "latest.pt"):
    if checkpoint.exists():
        diagnose(checkpoint, probes)
before_updates(seed, groups["32"])
"""

ALIGNMENT = """
from IPython.display import Audio, display
print("Listen for agreement with each reference. CTC feasibility alone cannot verify the words.")
for fraction, filename, text in alignment_check(groups["32"]):
    print("Reference", repr(text), "minimum frame use", format(fraction, ".1%"))
    display(Audio(filename=str(training.root / filename)))
"""

STAGES = """
def experiment():
    source_path = seed
    settings = [(1.0, False), (.25, False), (.25, True)]
    for name, epochs in (("32", 40), ("128", 25), ("30m", 15), ("2h", 10)):
        group = groups[name]
        print("Stage", name, len(group), "clips", len({r["speaker"] for r in group.rows}), "speakers")
        candidates = []
        for rate, retain in settings:
            folder = run / f"{name}-scale-{rate}-retain-{retain}"
            def progress(epoch, phase, i, total, loss=None):
                if i == 1 or i == total or i % 100 == 0:
                    print(folder.name, "epoch", epoch, phase, i, "/", total, "loss", loss, flush=True)
            path = transition(folder, group, dev, source_path, rate, epochs,
                              retain_stats=retain, progress=progress)
            candidates.append(path)
            diagnose(path, {"original": groups["4"], "held": dev}, show=2)
        chosen = promote(candidates)
        if chosen is None:
            print("Review the training probes before proceeding beyond", name)
            break
        source_path = chosen
        selected = load(chosen)
        settings = [(selected["lr_scale"], selected["retain_stats"])]
        print("Selected", chosen, "peak learning rate", .002 * selected["lr_scale"])
        # Use the same app decoder and held-out recordings for all promoted stages.
        manifest = root / f"v4-{name}.jsonl"
        manifest.write_text("".join(json.dumps(row) + chr(10) for row in group.rows + validation.rows), encoding="utf8")
        replay = chosen.parent / "live.json"
        if replay.exists():
            scores = json.loads(replay.read_text())
        else:
            print("Scoring live replay on all validation clips...", flush=True)
            with tempfile.TemporaryDirectory() as tmp:
                scores = export(chosen, manifest, Path(tmp) / "candidate.pt")
            replay.write_text(json.dumps(scores), encoding="utf8")
        print("Full live validation", scores, flush=True)
        if name == MAX_STAGE:
            break

experiment()
"""

CONTINUE_INTRO = """
# Hindi V4 · Continue from two hours to ten

Use the Drive account containing your completed V4 stages. Choose a GPU,
enable the HF_TOKEN read secret for IndicVoices, then Run all. If prompted,
enter the replacement token in the hidden input. A new runtime downloads
the pinned corpus again. No laptop dataset or V3 warmup checkpoint is needed.

The comparison replays the 30-minute baseline and available two-hour
checkpoints on identical validation speech. Only a live improvement can
start training. The ten-hour stage runs for up to 30 epochs and saves
progress every 100 batches. Rerun unchanged to resume. All new files stay
under real-hi-v4/10h-live-v1. The app model remains unchanged.
"""

CONTINUE_SETUP = """
from pathlib import Path
run = Path("/content/drive/MyDrive/local-asr-checkpoints/real-hi-v4")
if not run.is_dir():
    from google.colab import drive
    drive.mount("/content/drive", timeout_ms=300000)
baseline = run / "30m-scale-0.25-retain-False" / "latest.pt"
two_hours = run / "2h-scale-0.25-retain-False"
output = run / "10h-live-v1"
if not baseline.is_file() or not (two_hours / "latest.pt").is_file():
    raise FileNotFoundError(f"Check the V4 30m and 2h checkpoint folders under {run}")
print("Continuation folder", output)
"""

COMPARE = """
from scripts.hindi_v4_continue import compare, continue_training
groups = curriculum(training)
if "10h" not in groups:
    raise ValueError("The full ten-hour corpus is required")
print("Ten-hour training clips", len(groups["10h"]), "validation clips", len(validation))
source_path, reference = compare(output / "comparison", baseline, two_hours, groups, validation)
"""

CONTINUE_TRAIN = """
if not torch.cuda.is_available():
    raise RuntimeError("Comparison saved to Drive. Select a GPU and run all cells to continue.")
candidate = continue_training(output, groups["10h"], validation, source_path, reference)
"""

if __name__ == "__main__":
    for continuation in (False, True):
        suffix = "_10h" if continuation else ""
        path = ROOT / f"notebooks/colab_hindi_v4{suffix}.ipynb"
        path.write_text(
            json.dumps(build(continuation), indent=1) + "\n", encoding="utf8"
        )
