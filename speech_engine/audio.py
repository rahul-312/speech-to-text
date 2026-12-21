"""Causal mono PCM16LE to log-Mel features. One stream per recording."""

import numpy as np

from .config import BINS, FFT_SIZE, HOP, RATE, SAMPLE_BYTES, WINDOW


def _mel_filters():
    # Equal steps on the HTK Mel scale, triangular weights in Hz.
    edges = 700 * np.expm1(np.linspace(0, np.log1p(RATE / 1400), BINS + 2))
    hz = np.fft.rfftfreq(FFT_SIZE, 1 / RATE)[:, None]
    rising = (hz - edges[:-2]) / (edges[1:-1] - edges[:-2])
    falling = (edges[2:] - hz) / (edges[2:] - edges[1:-1])
    return np.maximum(0, np.minimum(rising, falling))


_FILTERS = _mel_filters()
_WINDOW = np.hamming(WINDOW) / 32768


def log_mel(frames: np.ndarray) -> np.ndarray:
    """Transform rows of 400 signed PCM samples before training-set normalization."""
    spectrum = np.fft.rfft(frames * _WINDOW, n=FFT_SIZE)
    energy = (np.abs(spectrum) ** 2) @ _FILTERS
    return np.log(np.maximum(energy, 1e-10)).astype(np.float32)


class FeatureStream:
    def __init__(self):
        self._pending = b""
        self._has_frames = False
        self._closed = False

    def push(self, pcm: bytes) -> np.ndarray:
        if self._closed:
            raise RuntimeError("Recording already finished")
        data = self._pending + pcm
        if len(data) < SAMPLE_BYTES * WINDOW:
            self._pending = data
            return np.empty((0, BINS), dtype=np.float32)

        # An input boundary can even split the two bytes of one sample.
        samples = np.frombuffer(data, dtype="<i2", count=len(data) // SAMPLE_BYTES)
        frames = np.lib.stride_tricks.sliding_window_view(samples, WINDOW)[::HOP]
        self._pending = data[SAMPLE_BYTES * HOP * len(frames) :]
        self._has_frames = True
        return log_mel(frames)

    def finish(self) -> np.ndarray:
        """Right-pad once only if some samples have never appeared in a frame."""
        if len(self._pending) % SAMPLE_BYTES:
            raise ValueError("Incomplete PCM16 sample")
        overlap = WINDOW - HOP if self._has_frames else 0
        tail = self._pending
        self._pending = b""
        self._closed = True
        if len(tail) <= SAMPLE_BYTES * overlap:
            return np.empty((0, BINS), dtype=np.float32)
        frame = np.frombuffer(tail.ljust(SAMPLE_BYTES * WINDOW, b"\0"), dtype="<i2")
        return log_mel(frame[None, :])
