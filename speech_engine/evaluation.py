"""Score a tiny CTC checkpoint without printing recordings or transcripts."""

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from .data import normalize


def distance(reference, prediction):
    """Levenshtein distance with one row of working memory."""
    if len(prediction) > len(reference):
        reference, prediction = prediction, reference
    row = list(range(len(prediction) + 1))
    for i, expected in enumerate(reference, 1):
        previous = row
        row = [i]
        for j, actual in enumerate(prediction, 1):
            row.append(
                min(
                    row[-1] + 1, previous[j] + 1, previous[j - 1] + (expected != actual)
                )
            )
    return row[-1]


def score(pairs):
    counts = defaultdict(Counter)
    for language, reference, prediction in pairs:
        ref, hyp = normalize(reference), normalize(prediction)
        if not ref:
            raise ValueError("Empty reference")
        counts[language].update(
            clips=1,
            exact=int(ref == hyp),
            characters=len(ref),
            character_errors=distance(ref, hyp),
            words=len(ref.split()),
            word_errors=distance(ref.split(), hyp.split()),
        )
    if not counts:
        raise ValueError("No clips for the requested split")
    return {
        lang: {
            **c,
            "cer": c["character_errors"] / c["characters"],
            "wer": c["word_errors"] / c["words"],
        }
        for lang, c in counts.items()
    }


def evaluate(checkpoint, labels=None, split="validation"):
    import torch

    from .model import TinyCTC
    from .streaming import EncoderStream, GreedyStream
    from .training import prepare, read_features, reviewed, tones

    if split not in ("validation", "train"):
        raise ValueError("Use train or validation")
    selected = []
    examples = list(
        reviewed(labels, evaluation_rows=selected, split=split) if labels else tones()
    )
    tokenizer, _, _, _, fingerprint = prepare(examples)
    state = torch.load(checkpoint, map_location="cpu", weights_only=True)
    if (
        state["version"] != 1
        or state["batch"] != fingerprint
        or state["characters"] != tokenizer.characters
    ):
        raise ValueError("Checkpoint does not match training data")
    model = TinyCTC(tokenizer.size)
    model.load_state_dict(state["model"])
    model.eval()

    def predictions():
        if labels:
            root = labels.resolve().parent
            rows = (
                (r["language"], read_features(root, r), r["normalized"])
                for r in selected
            )
        else:
            rows = (("tones", x, text) for x, text in examples)
        for language, x, text in rows:
            encoder, decoder = EncoderStream(model), GreedyStream()
            frames = (x - state["mean"]) / state["std"]
            ids = []
            for block in frames.split(10):
                ids.extend(decoder.push(encoder.push(block)))
            ids.extend(decoder.push(encoder.push(frames[:0], final=True)))
            yield language, text, tokenizer.decode(ids, errors="replace")

    return {
        "split": split if labels else "synthetic-train",
        "steps": state["step"],
        "metrics": score(predictions()),
    }


if __name__ == "__main__":
    import torch

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument(
        "--split", choices=["train", "validation"], default="validation"
    )
    args = parser.parse_args()
    torch.set_num_threads(1)
    print(json.dumps(evaluate(args.checkpoint, args.labels, args.split), indent=2))
