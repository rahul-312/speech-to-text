"""Training-only waveform speed perturbation and log-Mel masking."""

from functools import lru_cache

import numpy as np


@lru_cache(maxsize=2)
def _kernels(speed):
    # Ten fractional delays cover both 9/10 and 11/10 source-sample strides.
    # Low-pass before decimating so high frequencies do not fold into speech.
    offsets = np.arange(-32, 33) - np.arange(10)[:, None] / 10
    cutoff = min(1.0, 10 / speed) * 0.95
    taps = np.sinc(offsets * cutoff) * np.kaiser(65, 8.6)
    return (taps / taps.sum(axis=1, keepdims=True)).astype(np.float32)


def change_speed(pcm, speed):
    """Resample mono PCM16 by a factor expressed in tenths, retaining 16 kHz."""
    if speed == 10:
        return pcm
    if speed not in (9, 11):
        raise ValueError("Expected speed in tenths of 9, 10 or 11")
    source = np.frombuffer(pcm, dtype="<i2").astype(np.float32)
    windows = np.lib.stride_tricks.sliding_window_view(np.pad(source, 32), 65)
    out = np.empty((len(source) * 10 + speed - 1) // speed, dtype=np.float32)
    kernels = _kernels(speed)
    for i in range(10):
        start, phase = divmod(i * speed, 10)
        out[i::10] = np.einsum("ij,j->i", windows[start::speed], kernels[phase])
    return np.clip(np.rint(out), -32768, 32767).astype("<i2").tobytes()


def mask_features(frames, rng):
    """Mask one time span and one frequency span before batch padding."""
    masked = frames.clone()
    for axis, limit in enumerate((min(40, len(frames) // 10), 8)):
        size = frames.size(axis)
        width = int(rng.integers(min(limit, size // 2) + 1))
        start = int(rng.integers(size - width + 1))
        masked.narrow(axis, start, width).zero_()
    return masked
