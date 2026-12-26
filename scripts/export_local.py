"""Bundle TinyCTC and its training-text character model, then replay validation."""

import argparse
import json
import wave
from pathlib import Path

import torch

from speech_engine.beam import fit_context
from speech_engine.evaluation import score
from speech_engine.live import LiveDecoder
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

    def replay():
        for row in validation:
            engine = LiveDecoder(output)
            events = []
            with wave.open(str(data.root / row["path"])) as wav:
                while pcm := wav.readframes(1600):
                    events.extend(engine.push(pcm))
            events.extend(engine.push(None))
            text = " ".join(t for kind, t in events if kind == "final")
            yield row["language"], row["normalized"], text

    return score(replay())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("labels", type=Path)
    parser.add_argument("output", type=Path)
    torch.set_num_threads(1)
    print(json.dumps(export(**vars(parser.parse_args())), indent=2))
