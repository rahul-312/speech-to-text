"""Compare constant and cosine learning rates on the same four Hindi clips."""

import argparse
import json
from pathlib import Path

import torch

from speech_engine.data import read_labels
from speech_engine.model import TinyCTC
from speech_engine.tokenizer import Tokenizer
from speech_engine.training import Recordings, reviewed, train, validate


def subset(labels):
    speakers = set()
    groups = {"train": [], "validation": []}
    for row in read_labels(labels):
        group = groups.get(row["split"])
        if group is None or len(group) == 4 or row["speaker"] in speakers:
            continue
        if 5 <= row["duration_s"] <= 9:
            group.append(row)
            speakers.add(row["speaker"])
    if len(speakers) != 8:
        raise ValueError("Need four distinct speakers per split with 5–9 s clips")
    return groups["train"] + groups["validation"]


def run(labels, output, updates):
    rows = subset(labels)
    output.mkdir()
    # Keep relative audio paths valid for the standalone checkpoint evaluator.
    pilot = labels.with_name(output.name + ".jsonl")
    with pilot.open("x", encoding="utf8") as stream:
        for row in rows:
            stream.write(json.dumps(row) + "\n")
    held_out = []
    data = reviewed(pilot, evaluation_rows=held_out)
    validation = Recordings(data.root, held_out)
    for name, horizon in (("constant", None), ("cosine", updates)):
        checkpoint = output / f"{name}.pt"
        with (output / f"{name}.jsonl").open("x", encoding="utf8") as log:
            result = train(
                data,
                checkpoint,
                epochs=updates,
                batch_size=4,
                validation=validation,
                decay_steps=horizon,
                report=lambda r: print(json.dumps(r), file=log, flush=True),
            )
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
        tokenizer = Tokenizer(state["characters"])
        model = TinyCTC(tokenizer.size)
        model.load_state_dict(state["model"])
        result["training"] = validate(
            model, data, tokenizer, state["mean"], state["std"]
        )
        (output / f"{name}.json").write_text(
            json.dumps(result, indent=2), encoding="utf8"
        )
        print(name, json.dumps(result), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--updates", type=int, default=300)
    args = parser.parse_args()
    torch.set_num_threads(1)
    run(args.labels, args.output, args.updates)
