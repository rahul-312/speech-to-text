"""Bundle TinyCTC and its training-text character model, then replay validation."""

import argparse
import json
from pathlib import Path

import torch

from speech_engine.beam import fit_context
from speech_engine.live import replay_validation
from speech_engine.training import prepare, reviewed, save_checkpoint


def export(checkpoint, labels, output):
    if output.exists():
        raise FileExistsError(output)
    validation = []
    data = reviewed(labels, evaluation_rows=validation)
    tokenizer, _, _, fingerprint = prepare(data)
    state = torch.load(checkpoint, map_location="cpu", weights_only=True)
    if state["batch"] != fingerprint or state["characters"] != tokenizer.characters:
        raise ValueError("Incompatible training data")
    state.pop("optimizer", None)
    state["contexts"] = fit_context(r["normalized"] for r in data.rows)
    save_checkpoint(output, state)

    return replay_validation(output, data.root, validation)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    torch.set_num_threads(1)
    print(json.dumps(export(**vars(parser.parse_args())), indent=2))
