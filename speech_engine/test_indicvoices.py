import io
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from scripts.indicvoices_corpus import import_corpus
from scripts.indicvoices_pilot import prepare, select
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

    def test_training_selection(self):
        rows = [sample(str(i), i + 1) for i in range(30)]
        rows[-1]["verbatim"] = "invalid"
        stage(rows, self.output)
        selected, rejected = select(self.output)
        self.assertEqual(rejected, {"flagged": 1})
        self.assertEqual(len(selected), 29)
        self.assertEqual({r["split"] for r in selected}, {"train", "validation"})
        with self.assertRaisesRegex(ValueError, "Insufficient coverage"):
            prepare(self.output)
        self.assertFalse((self.output / "labels.jsonl").exists())
        manifest = self.output / "review.jsonl"
        original = manifest.read_text("utf8")
        manifest.write_text(original.replace("hindi/train", "hindi/test"), "utf8")
        with self.assertRaisesRegex(ValueError, "pinned"):
            select(self.output)
        manifest.write_text(original, "utf8")
        (self.output / selected[0]["path"]).write_bytes(
            sample("changed", 60)["audio_filepath"]["bytes"]
        )
        with self.assertRaisesRegex(ValueError, "PCM changed"):
            select(self.output)

    @patch("scripts.indicvoices_corpus.stream")
    def test_corpus_space_check_precedes_network(self, stream):
        with patch("scripts.indicvoices_corpus.shutil.disk_usage") as usage:
            usage.return_value.free = 1000
            with self.assertRaisesRegex(OSError, "GiB"):
                import_corpus(self.output)
        stream.assert_not_called()
        self.assertFalse(self.output.exists())

    @patch("scripts.indicvoices_corpus.check_space")
    @patch("scripts.indicvoices_corpus.stream")
    def test_corpus_counts_only_eligible_audio(self, stream, space):
        def source():
            # SHA-256 of "0" and "1" start with 5 and 6, "9" with 1.
            yield sample("0", 1)
            yield sample("0", 2)  # speaker cap
            yield sample("1", 1)  # duplicate PCM
            yield sample("1", 3)
            yield sample("9", 4)  # training transcript
            yield dict(sample("9", 5), verbatim="wrong script")
            yield dict(sample("9", 6), verbatim="आज")
            self.fail("Read past split targets")

        stream.side_effect = source
        result = import_corpus(self.output, 2, 1, per_speaker=1)
        self.assertEqual(result["scanned"], 7)
        self.assertEqual(result["splits"]["train"]["speakers"], 2)
        self.assertEqual(result["splits"]["validation"]["seconds"], 1)
        self.assertEqual(len(list((self.output / "audio").glob("*.wav"))), 3)
        self.assertTrue((self.output / "v1/tokenizer.json").exists())
        with self.assertRaises(FileExistsError):
            import_corpus(self.output)

    @patch("scripts.indicvoices_corpus.check_space")
    @patch("scripts.indicvoices_corpus.stream")
    def test_corpus_shortfall_never_publishes(self, stream, space):
        stream.return_value = [sample("0", 2)]
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            import_corpus(self.output, 1, 1)
        self.assertFalse(self.output.exists())
