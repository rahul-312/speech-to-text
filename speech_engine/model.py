"""Small causal Conformer for CTC experiments."""

import torch
from torch import nn
from torch.nn import functional as F

from .config import BINS

CHUNK_STEPS = 4
LEFT_STEPS = 4 * CHUNK_STEPS
PRESETS = {
    "tiny": {"width": 64, "layers": 2, "dropout": 0.0},
    "small": {"width": 128, "layers": 6, "dropout": 0.1},
    "medium": {"width": 256, "layers": 8, "dropout": 0.1},
}


def model_config(preset=None, dropout=None, saved=None):
    config = dict(saved or PRESETS[preset or "tiny"])
    if preset is not None and any(
        config[k] != PRESETS[preset][k] for k in ("width", "layers")
    ):
        raise ValueError("Incompatible model size")
    if dropout is not None:
        config["dropout"] = dropout
    if saved is not None and saved != config:
        raise ValueError("Incompatible dropout")
    return config


class CausalConv(nn.Conv1d):
    def forward(self, x):
        return super().forward(F.pad(x, (self.kernel_size[0] - 1, 0)))


def feed_forward(width):
    return nn.Sequential(
        nn.LayerNorm(width),
        nn.Linear(width, width * 4),
        nn.SiLU(),
        nn.Linear(width * 4, width),
    )


class ConformerBlock(nn.Module):
    def __init__(self, width, dropout):
        super().__init__()
        self.dropout = nn.Dropout(dropout)
        self.first = feed_forward(width)
        self.norm = nn.LayerNorm(width)
        self.attention = nn.MultiheadAttention(width, 4, batch_first=True)
        self.gate = nn.Sequential(
            nn.LayerNorm(width), nn.Linear(width, width * 2), nn.GLU()
        )
        self.depthwise = CausalConv(width, width, 7, groups=width)
        self.project = nn.Sequential(
            nn.LayerNorm(width), nn.SiLU(), nn.Linear(width, width)
        )
        self.second = feed_forward(width)
        self.output = nn.LayerNorm(width)

    def forward(self, x, mask=None, *, cache=None):
        x = x + 0.5 * self.dropout(self.first(x))
        q = self.norm(x)
        if cache is None:
            x = x + self.dropout(
                self.attention(q, q, q, attn_mask=mask, need_weights=False)[0]
            )
        else:
            x = x + self.cached_attention(q, cache)
        gated = self.gate(x).transpose(1, 2)
        if cache is not None:
            gated = torch.cat([cache.get("conv", gated[..., :0]), gated], dim=-1)
            cache["conv"] = gated[..., 1 - self.depthwise.kernel_size[0] :].clone()
        conv = self.depthwise(gated)[..., -x.size(1) :]
        x = x + self.dropout(self.project(conv.transpose(1, 2)))
        return self.output(x + 0.5 * self.dropout(self.second(x)))

    def cached_attention(self, x, cache):
        attn = self.attention
        projections = F.linear(x, attn.in_proj_weight, attn.in_proj_bias)
        q, k, v = (
            part.reshape(1, x.size(1), attn.num_heads, -1).transpose(1, 2)
            for part in projections.chunk(3, dim=-1)
        )
        if "key" in cache:
            k = torch.cat([cache["key"], k], dim=2)
            v = torch.cat([cache["value"], v], dim=2)
        cache["key"] = k[:, :, -LEFT_STEPS:].clone()
        cache["value"] = v[:, :, -LEFT_STEPS:].clone()
        # Each query sees all cached steps plus its own causal prefix.
        allowed = torch.ones(x.size(1), k.size(2), device=x.device, dtype=torch.bool)
        allowed = allowed.tril(k.size(2) - x.size(1))
        out = F.scaled_dot_product_attention(q, k, v, attn_mask=allowed)
        return attn.out_proj(out.transpose(1, 2).reshape_as(x))


class TinyCTC(nn.Module):
    """Input [batch, frames, bins], optionally right-padded."""

    def __init__(self, vocabulary, width=64, layers=2, dropout=0.0):
        super().__init__()
        if not 0 <= dropout < 1:
            raise ValueError("Dropout must be in [0, 1)")
        self.subsample = nn.Sequential(
            CausalConv(BINS, width, 3, stride=2),
            nn.SiLU(),
            CausalConv(width, width, 3, stride=2),
            nn.SiLU(),
        )
        self.blocks = nn.ModuleList(
            ConformerBlock(width, dropout) for _ in range(layers)
        )
        self.head = nn.Linear(width, vocabulary)

    @classmethod
    def from_checkpoint(cls, state):
        model = cls(
            state["model"]["head.weight"].size(0), **state.get("architecture", {})
        )
        model.load_state_dict(state["model"])
        return model.eval()

    @staticmethod
    def output_lengths(lengths):
        return (lengths + 3) // 4

    def forward(self, features, lengths=None):
        x = self.subsample(features.transpose(1, 2)).transpose(1, 2)
        # Four 40 ms steps per chunk. Attend to four previous chunks
        # and the current chunk up to the query, never to a future frame.
        steps = torch.arange(x.size(1), device=x.device)
        query = steps[:, None]
        mask = (steps > query) | (
            steps < query // CHUNK_STEPS * CHUNK_STEPS - LEFT_STEPS
        )
        # Causality keeps padded keys out of every valid query. Zero padded
        # states explicitly without creating fully masked attention rows.
        padding = None
        if lengths is not None:
            padding = steps[None, :] >= self.output_lengths(lengths)[:, None]
        for block in self.blocks:
            x = block(x, mask)
            if padding is not None:
                x = x.masked_fill(padding.unsqueeze(-1), 0)
        return self.head(x)


def greedy_ids(logits):
    path = logits.argmax(-1).unique_consecutive()
    return path[path != 0].tolist()
