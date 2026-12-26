import json
import tempfile
import unittest
import wave
from pathlib import Path

from scripts.listening_review import generate

from .data import inspect_audio
from .evaluation import score
from .tokenizer import Tokenizer


class EvaluationTests(unittest.TestCase):
    def test_corpus_totals_and_unicode(self):
        metrics = score(
            [
                ("en", "a b", "a c"),
                ("en", "abc", ""),
                ("hinglish", "कल  meeting", "कल meeting"),
            ]
        )
        self.assertEqual(metrics["en"]["cer"], 4 / 6)
        self.assertEqual(metrics["en"]["empty_predictions"], 1)
        self.assertEqual(metrics["en"]["wer"], 2 / 3)
        self.assertEqual(metrics["hinglish"]["exact"], 1)
        self.assertEqual(score([("en", "a", "a b c")])["en"]["wer"], 2)
        with self.assertRaisesRegex(ValueError, "No clips"):
            score([])

    def test_invalid_predicted_bytes_count_as_errors(self):
        tokenizer = Tokenizer("a")
        with self.assertRaises(UnicodeDecodeError):
            tokenizer.decode([256])
        hyp = tokenizer.decode([256], errors="replace")
        self.assertEqual(score([("en", "a", hyp)])["en"]["cer"], 1)

    def test_listening_page_orders_flags_escapes_text_and_checks_pcm(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with wave.open(str(root / "a b.wav"), "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(bytes(800))
            labels = root / "review.jsonl"
            row = {
                "path": "a b.wav",
                "text": "<script>",
                "split": "train",
                "pcm_sha256": inspect_audio(root / "a b.wav")[1],
            }
            labels.write_text(
                json.dumps(row) + "\n" + json.dumps(dict(row, flags=["x"])),
                encoding="utf8",
            )
            page = generate(labels).read_text("utf8")
            self.assertLess(page.index("Line 2"), page.index("Line 1"))
            self.assertNotIn("<script>", page)
            self.assertIn("a%20b.wav", page)
            for path in ("../escape.wav", "a b.wav"):
                labels.write_text(
                    json.dumps(dict(row, path=path, pcm_sha256="bad")), encoding="utf8"
                )
                with self.assertRaises(ValueError):
                    generate(labels)
