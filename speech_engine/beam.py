"""Streaming CTC prefix search with a character model fitted on training text."""

from collections import Counter, defaultdict


def fit_context(texts):
    counts = defaultdict(Counter)
    for text in texts:
        prefix = ""
        for char in text:
            for size in range(len(prefix) + 1):
                counts[prefix[size:]][char] += 1
            prefix = (prefix + char)[-5:]
    result = {}
    for context, hist in counts.items():
        total = hist.total() + 2
        result[context] = {char: n / total for char, n in hist.items()}
    return result


class PrefixBeam:
    """Keep separate path mass for prefixes ending in blank and nonblank."""

    def __init__(self, tokenizer, contexts, width=12):
        self.characters = tokenizer.characters
        self.start = tokenizer.start
        self.contexts = contexts
        self.width = width
        self.paths = {"": (1.0, 0.0)}

    def factor(self, prefix, char):
        context = prefix[-5:]
        backoff = 1.0
        while True:
            probability = self.contexts.get(context, {}).get(char)
            if probability or not context:
                return 3.5 * (backoff * (probability or 0.0001)) ** 0.65
            context = context[1:]
            backoff *= 0.48

    def push(self, logits):
        # Byte fallback IDs have no positive acoustic targets during training.
        probs = logits.softmax(-1)
        values, indices = probs[:, self.start :].topk(min(8, len(self.characters)))
        for blank, weights, ids in zip(
            probs[:, 0].tolist(), values.tolist(), indices.tolist(), strict=True
        ):
            paths = defaultdict(lambda: [0.0, 0.0])
            for prefix, (b, nb) in self.paths.items():
                paths[prefix][0] += (b + nb) * blank
                for weight, index in zip(weights, ids, strict=True):
                    if weight < 1e-6:
                        continue
                    char = self.characters[index]
                    if prefix.endswith(char):
                        paths[prefix][1] += nb * weight
                        mass = b
                    else:
                        mass = b + nb
                    if mass and not (
                        char == " " and (not prefix or prefix.endswith(" "))
                    ):
                        paths[prefix + char][1] += (
                            mass * weight * self.factor(prefix, char)
                        )
            ranked = sorted(paths, key=lambda p: sum(paths[p]), reverse=True)[
                : self.width
            ]
            scale = max(sum(paths[ranked[0]]), 1e-30)
            self.paths = {p: (paths[p][0] / scale, paths[p][1] / scale) for p in ranked}
        return next(iter(self.paths)).strip()
