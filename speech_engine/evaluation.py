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
            empty_predictions=int(not hyp),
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


def check_parity(cached, reference, ids):
    import torch

    from .model import greedy_ids

    if cached.shape != reference.shape:
        raise ValueError("Cached and full encoder output shapes differ")
    if not torch.isfinite(reference).all() or not torch.allclose(
        cached, reference, atol=1e-5, rtol=1e-5
    ):
        raise ValueError("Cached and full encoder logits disagree")
    if ids != greedy_ids(reference):
        raise ValueError("Streaming and full CTC token sequences disagree")
    return (cached - reference).abs().max().item()


def evaluate(checkpoint, labels=None, split="validation", *, verify_cache=False):
    import torch

    from .model import TinyCTC
    from .streaming import EncoderStream, GreedyStream
    from .training import prepare, read_features, reviewed, tones

    if split not in ("validation", "train"):
        raise ValueError("Use train or validation")
    selected = []
    examples = (
        reviewed(labels, evaluation_rows=selected, split=split)
        if labels
        else list(tones())
    )
    tokenizer, _, _, fingerprint = prepare(examples)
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
    parity = {"clips": 0, "max_abs_logit_error": 0.0}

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
            outputs = []
            for block in (*frames.split(10), frames[:0]):
                logits = encoder.push(block, final=len(block) == 0)
                ids.extend(decoder.push(logits))
                if verify_cache:
                    outputs.append(logits)
            if verify_cache:
                with torch.inference_mode():
                    error = check_parity(
                        torch.cat(outputs), model(frames[None])[0], ids
                    )
                parity["clips"] += 1
                parity["max_abs_logit_error"] = max(
                    parity["max_abs_logit_error"], error
                )
            yield language, text, tokenizer.decode(ids, errors="replace")

    result = {
        "split": split if labels else "synthetic-train",
        "steps": state["step"],
        "metrics": score(predictions()),
    }
    if verify_cache:
        result["cache_parity"] = parity
    return result


if __name__ == "__main__":
    import torch

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkpoint", type=Path)
    parser.add_argument("--labels", type=Path)
    parser.add_argument(
        "--verify-cache",
        action="store_true",
        help="Compare streaming logits and CTC tokens with full masked inference",
    )
    parser.add_argument(
        "--split", choices=["train", "validation"], default="validation"
    )
    args = parser.parse_args()
    torch.set_num_threads(1)
    result = evaluate(
        args.checkpoint, args.labels, args.split, verify_cache=args.verify_cache
    )
    print(json.dumps(result, indent=2))
