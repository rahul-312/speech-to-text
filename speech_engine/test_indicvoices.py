import io
import json
import tempfile
import unittest
import wave
from pathlib import Path

from scripts.stage_indicvoices import stage


def sample(speaker, value, rate=16000):
    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", ""))
        wav.writeframes(bytes([value, 0]) * rate)
    return {
        "speaker_id": speaker,
        "audio_filepath": {"bytes": data.getvalue()},
        "verbatim": "कल",
        "text": "fallback",
    }


class IndicVoicesTests(unittest.TestCase):
    def setUp(self):
        try:
            import soundfile  # noqa: F401
        except ImportError:
            self.skipTest("Optional soundfile unavailable")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.output = Path(tmp.name) / "review"

    def test_caps_duplicates_and_review(self):
        def rows():
            yield sample("private-a", 1)
            yield sample("private-a", 2)
            yield sample("private-b", 1)
            yield sample("private-b", 3)
            self.fail("Read past duration limit")

        result = stage(rows(), self.output, seconds=2, per_speaker=1)
        self.assertEqual(
            result, {"scanned": 4, "clips": 2, "speakers": 2, "seconds": 2}
        )
        raw = (self.output / "review.jsonl").read_text("utf8")
        self.assertNotIn("private-", raw)
        record = json.loads(raw.splitlines()[0])
        self.assertIsNone(record["consent"])
        self.assertEqual(record["text"], "कल")
        self.assertTrue((self.output / "listen.html").exists())
        with self.assertRaises(FileExistsError):
            stage([], self.output)

    def test_scan_limit_and_interrupted_stream(self):
        with self.assertRaisesRegex(ValueError, "No eligible"):
            stage([sample("a", 1, 8000), sample("b", 1)], self.output, scan=1)

        def interrupted():
            yield sample("a", 2)
            raise ConnectionError

        with self.assertRaises(ConnectionError):
            stage(interrupted(), self.output)
        self.assertFalse(self.output.exists())
