"""Local TinyCTC inference. Share frozen weights, never per-utterance state."""

import wave
from functools import lru_cache

import numpy as np
import torch

from .audio import FeatureStream
from .beam import PrefixBeam
from .config import BINS, RATE, SAMPLES_PER_CHUNK
from .model import TinyCTC
from .streaming import EncoderStream, GreedyStream
from .tokenizer import Tokenizer


def replay_validation(path, root, rows, progress=None):
    """Score the app's final transcripts, including its normal endpoint handling."""
    from .evaluation import score

    def predictions():
        for i, row in enumerate(rows, 1):
            engine = LiveDecoder(path)
            events = []
            with wave.open(str(root / row["path"])) as wav:
                while pcm := wav.readframes(1600):
                    events.extend(engine.push(pcm))
            events.extend(engine.push(None))
            text = " ".join(t for kind, t in events if kind == "final")
            yield row["language"], row["normalized"], text
            if progress:
                progress(i, len(rows))

    return score(predictions())


@lru_cache(maxsize=1)
def load_model(path, modified_ns):
    # Include mtime in the key so new recordings pick up atomic replacements.
    torch.set_num_threads(1)
    state = torch.load(path, map_location="cpu", weights_only=True)
    if state["version"] != 1:
        raise ValueError("Unknown model version")
    tokenizer = Tokenizer(state["characters"])
    model = TinyCTC.from_checkpoint(state)
    mean, std = state["mean"], state["std"]
    if (
        any(x.shape != (BINS,) or not torch.isfinite(x).all() for x in (mean, std))
        or (std <= 0).any()
    ):
        raise ValueError("Invalid feature statistics")
    return model.eval(), tokenizer, mean, std, state.get("contexts")


class LiveDecoder:
    def __init__(self, path, language="auto"):
        self.model, self.tokenizer, self.mean, self.std, self.contexts = load_model(
            path, path.stat().st_mtime_ns
        )
        self.buffer = bytearray()
        self.allowed = None
        if language != "auto":
            if language not in ("hi", "en"):
                raise ValueError("Expected auto, hi or en")
            letters = [
                ("a" <= c.lower() <= "z")
                if language == "en"
                else ("\u0900" <= c <= "\u097f")
                for c in self.tokenizer.characters
            ]
            if not any(letters):
                raise ValueError("Language missing from model")
            self.allowed = torch.tensor(
                [True]
                + [False] * 256
                + [
                    match or c == " "
                    for match, c in zip(letters, self.tokenizer.characters, strict=True)
                ]
            )
        self.reset()

    def reset(self):
        self.features = FeatureStream()
        self.encoder = EncoderStream(self.model)
        self.decoder = GreedyStream()
        self.beam = PrefixBeam(self.tokenizer, self.contexts) if self.contexts else None
        self.tokens = []
        self.silence = self.samples = 0
        self.last = ""

    def decode(self, frames, final=False):
        normalized = (torch.from_numpy(frames) - self.mean) / self.std
        logits = self.encoder.push(normalized, final=final)
        if self.allowed is not None:
            logits = logits.masked_fill(~self.allowed, float("-inf"))
        if self.beam:
            return self.beam.push(logits)
        self.tokens.extend(self.decoder.push(logits))
        # Byte fallback tokens can include control characters, including NUL.
        return "".join(
            c
            for c in self.tokenizer.decode(self.tokens, errors="replace")
            if c.isprintable()
        ).strip()

    def flush(self):
        if self.samples:
            text = self.decode(self.features.finish(), final=True)
            self.reset()
            if text:
                yield "final", text

    def process(self, pcm):
        count = len(pcm) // 2
        quiet = np.mean(np.frombuffer(pcm, dtype="<i2").astype(np.float32) ** 2) < 50**2
        if quiet and not self.samples:
            return
        self.samples += count
        self.silence = self.silence + count if quiet else 0
        text = self.decode(self.features.push(pcm))
        if self.silence >= RATE * 0.6 or self.samples >= RATE * 20:
            yield from self.flush()
        elif text and text != self.last:
            self.last = text
            yield "interim", text

    def push(self, pcm):
        events = []
        if pcm is None:
            if self.buffer:
                events.extend(self.process(bytes(self.buffer)))
                self.buffer.clear()
            events.extend(self.flush())
        else:
            self.buffer.extend(pcm)
            size = SAMPLES_PER_CHUNK * 2
            while len(self.buffer) >= size:
                events.extend(self.process(bytes(self.buffer[:size])))
                del self.buffer[:size]
        return events
