"""Per-recording cached inference on normalized 80-bin feature frames."""

import torch

from .config import BINS
from .model import CHUNK_STEPS

CHUNK_FRAMES = CHUNK_STEPS * 4


class EncoderStream:
    def __init__(self, model):
        if model.training:
            raise ValueError("Set the model to eval mode first")
        self.model = model
        self.cache = [{} for _ in model.blocks]
        self.pending = model.head.weight.new_empty(0, BINS)
        self.history = self.pending
        self.closed = False

    @torch.inference_mode()
    def push(self, frames, *, final=False):
        if self.closed:
            raise ValueError("Stream already finished")
        data = torch.cat([self.pending, frames])
        end = len(data) if final else len(data) // CHUNK_FRAMES * CHUNK_FRAMES
        logits = []
        for offset in range(0, end, CHUNK_FRAMES):
            chunk = data[offset : offset + CHUNK_FRAMES]
            # Two stride-2 convolutions use six preceding frames. Keep
            # eight to align the stride with the beginning of the recording.
            context = torch.cat([self.history, chunk])
            x = self.model.subsample(context.T[None]).transpose(1, 2)
            x = x[:, len(self.history) // 4 :]
            self.history = context[-8:].clone()
            for block, state in zip(self.model.blocks, self.cache, strict=True):
                x = block(x, cache=state)
            logits.append(self.model.head(x[0]))
        self.pending = data[end:].clone()
        self.closed = final
        if final:
            self.cache.clear()
            self.history = self.pending
        if not logits:
            return data.new_empty(0, self.model.head.out_features)
        return torch.cat(logits)


class GreedyStream:
    def __init__(self):
        self.previous = 0

    def push(self, logits):
        tokens = []
        for token in logits.argmax(-1).unique_consecutive().tolist():
            if token and token != self.previous:
                tokens.append(token)
            self.previous = token
        return tokens
