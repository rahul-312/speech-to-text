import unittest

import numpy as np

from scripts.common_voice_pilot import resample


class CommonVoiceTests(unittest.TestCase):
    def test_remove_leading_zero_samples_only(self):
        signal = np.zeros(32000)
        signal[8000] = 0.001
        signal[16000] = 0.5
        pcm = np.frombuffer(resample(signal, 32000), dtype="<i2")
        self.assertNotEqual(pcm[0], 0)
        self.assertGreater(len(pcm), 11999)
        self.assertLess(len(pcm), 12100)
        self.assertEqual(np.argmax(pcm), len(pcm) - 8000)
        self.assertEqual(pcm[-1], 0)

    def test_anti_alias_filter(self):
        t = np.arange(32000) / 32000
        for hz, expected in [(1000, 16384), (12000, 0)]:
            x = 0.5 * np.sin(2 * np.pi * hz * t)
            pcm = np.frombuffer(resample(x, 32000), dtype="<i2")
            self.assertAlmostEqual(np.abs(pcm[100:-100]).max(), expected, delta=3)

    def test_invalid_input(self):
        for x in (
            np.zeros(200),
            np.full(200, np.nan),
            np.ones((200, 2)),
            np.full(200, 2.0),
        ):
            with self.assertRaises(ValueError):
                resample(x, 32000)
