import unittest
import wave
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np

from .audio import FeatureStream
from .replay import replay


def offline(samples):
    """Whole-recording reference with explicit frame offsets and per-band sums."""
    if not len(samples):
        return np.empty((0, 80))
    count = 1 + max(0, (len(samples) - 400 + 159) // 160)
    padded = np.pad(samples, (0, (count - 1) * 160 + 400 - len(samples)))
    frames = np.stack([padded[i * 160 : i * 160 + 400] for i in range(count)])
    window = 0.54 - 0.46 * np.cos(2 * np.pi * np.arange(400) / 399)
    power = abs(np.fft.rfft(frames / 32768 * window, 512)) ** 2
    edges = np.geomspace(700, 8700, 82) - 700
    bands = []
    for i in range(80):
        weights = np.interp(np.arange(257) * 31.25, edges[i : i + 3], [0, 1, 0])
        bands.append((power * weights).sum(axis=1))
    return np.log(np.maximum(np.stack(bands, axis=1), 1e-10))


class AudioTests(unittest.TestCase):
    def test_arbitrary_boundaries(self):
        rng = np.random.default_rng(42)
        for size in (0, 1, 239, 399, 400, 401, 559, 560, 561, 1600, 16123):
            samples = rng.integers(-32768, 32768, size, dtype="<i2")
            data = samples.tobytes()
            expected = offline(samples)
            for chunk in (1, 319, 3200, 0):
                with self.subTest(size=size, chunk=chunk):
                    stream = FeatureStream()
                    batches = []
                    pos = 0
                    while pos < len(data):
                        end = pos + (chunk or int(rng.integers(1, 5000)))
                        batches.append(stream.push(data[pos:end]))
                        pos = end
                    batches.append(stream.finish())
                    actual = np.concatenate(batches)
                    self.assertEqual(actual.dtype, np.float32)
                    np.testing.assert_allclose(actual, expected, atol=2e-6)

    def test_silence_and_stop(self):
        stream = FeatureStream()
        self.assertEqual(stream.push(bytes(798)).shape, (0, 80))
        first = stream.push(bytes(2))
        self.assertEqual(first.shape, (1, 80))
        np.testing.assert_allclose(first, np.log(1e-10))
        self.assertEqual(len(stream.push(bytes(3200))), 10)
        self.assertEqual(len(stream.finish()), 0)
        with self.assertRaises(RuntimeError):
            stream.push(bytes(800))

    def test_last_sample_survives_stop(self):
        stream = FeatureStream()
        stream.push(bytes(800) + b"\xff\x7f")
        self.assertTrue(np.any(stream.finish() > -20))
        self.assertEqual(len(stream.finish()), 0)

    def test_incomplete_sample(self):
        stream = FeatureStream()
        stream.push(bytes(801))
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            stream.finish()

    def test_replay(self):
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / "sample.wav")
            for rate in (16000, 24000):
                with wave.open(path, "wb") as wav:
                    wav.setparams((1, 2, rate, 0, "NONE", ""))
                    wav.writeframes(bytes(3202))
                if rate == 24000:
                    with self.assertRaisesRegex(ValueError, "16 kHz"):
                        replay(path, fast=True)
                else:
                    with redirect_stdout(StringIO()) as output:
                        replay(path, fast=True)
                    self.assertIn(
                        "samples=1601 messages=2 frames=9 flush_frames=1",
                        output.getvalue(),
                    )

    def test_empty_replay(self):
        with TemporaryDirectory() as directory:
            path = str(Path(directory) / "empty.wav")
            with wave.open(path, "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
            with self.assertRaisesRegex(ValueError, "Empty"):
                replay(path, fast=True)
