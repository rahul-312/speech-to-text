"""Reversible character vocabulary with UTF-8 fallback for unseen characters."""

import json
from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path


@dataclass(frozen=True)
class Tokenizer:
    characters: str
    blank_id = 0
    # IDs 1 through 256 always represent a single byte.
    start = 257

    @classmethod
    def load(cls, path: Path):
        spec = json.loads(path.read_text(encoding="utf-8"))
        if spec["version"] != 1:
            raise ValueError("Unknown tokenizer version")
        return cls(spec["characters"])

    @classmethod
    def fit(cls, training_texts: Iterable[str]):
        counts = Counter()
        for text in training_texts:
            counts.update(text)
        if not counts:
            raise ValueError("No training text")
        return cls("".join(sorted(counts, key=lambda c: (-counts[c], c))))

    @property
    def size(self):
        return self.start + len(self.characters)

    @cached_property
    def _lookup(self):
        return {c: i for i, c in enumerate(self.characters, self.start)}

    def encode(self, text: str) -> list[int]:
        lookup = self._lookup
        result = []
        for char in text:
            if char in lookup:
                result.append(lookup[char])
            else:
                result.extend(b + 1 for b in char.encode("utf-8"))
        return result

    def decode(self, ids: Iterable[int], *, errors="strict") -> str:
        """Decode labels after the caller removes CTC blanks and repeats."""
        data = bytearray()
        for token in ids:
            if not 0 < token < self.size:
                raise ValueError(f"Invalid label ID {token}")
            if token < self.start:
                data.append(token - 1)
            else:
                data.extend(self.characters[token - self.start].encode("utf-8"))
        return data.decode("utf-8", errors=errors)
