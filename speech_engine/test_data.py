import hashlib
import json
import tempfile
import unittest
import wave
from pathlib import Path

from .config import RATE
from .data import build, normalize, validate_language
from .tokenizer import Tokenizer


class DatasetTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.labels = self.root / "labels.jsonl"
        self.output = self.root / "v1"
        self.rows = []
        for i, (split, language, text) in enumerate(
            [
                ("train", "hinglish", "  कल   Django चलाओ "),
                ("validation", "hi", "फिर से बोलिए"),
                ("test", "en", "Quick check"),
            ]
        ):
            name = f"{i}.wav"
            self.write_audio(name, i)
            self.rows.append(
                {
                    "path": name,
                    "speaker": f"s{i}",
                    "split": split,
                    "language": language,
                    "text": text,
                    "consent": True,
                    "source": "fixture",
                    "permitted_uses": "unit tests",
                }
            )

    def write_audio(self, name, value, rate=RATE):
        with wave.open(str(self.root / name), "wb") as wav:
            wav.setparams((1, 2, rate, 0, "NONE", ""))
            wav.writeframes(value.to_bytes(2, "little") * (RATE // 2))

    def prepare(self):
        self.labels.write_text("\n".join(map(json.dumps, self.rows)), encoding="utf-8")
        return build(self.labels, self.output)

    def test_release(self):
        self.assertEqual(self.prepare()["train", "hinglish"], 1)
        manifest = (self.output / "manifest.jsonl").read_bytes()
        rows = list(map(json.loads, manifest.splitlines()))
        self.assertEqual(rows[0]["text"], self.rows[0]["text"])
        self.assertEqual(rows[0]["normalized"], "कल Django चलाओ")
        self.assertEqual(rows[0]["duration_s"], 0.5)
        spec = self.output / "tokenizer.json"
        self.assertEqual(
            json.loads(spec.read_bytes())["manifest_sha256"],
            hashlib.sha256(manifest).hexdigest(),
        )
        tokenizer = Tokenizer.load(spec)
        self.assertEqual(set(tokenizer.characters), set(rows[0]["normalized"]))
        for row in rows:
            text = row["normalized"]
            ids = tokenizer.encode(text)
            self.assertNotIn(0, ids)
            self.assertEqual(tokenizer.decode(ids), text)
        with self.assertRaisesRegex(ValueError, "new dataset"):
            self.prepare()

    def test_multilingual_release(self):
        for row, language, text in zip(
            self.rows,
            ["kn+en", "te", "te+kn+en"],
            ["ನಾಳೆ meeting ಇದೆ", "మీరు ఎలా ఉన్నారు", "ನಮಸ್ಕಾರ hello నమస్తే"],
            strict=True,
        ):
            row.update(language=language, text=text)
        counts = self.prepare()
        self.assertEqual(counts["train", "en+kn"], 1)
        self.assertEqual(counts["test", "en+kn+te"], 1)
        tokenizer = Tokenizer.load(self.output / "tokenizer.json")
        for row in self.rows:
            text = normalize(row["text"])
            self.assertEqual(tokenizer.decode(tokenizer.encode(text)), text)

    def test_script_labels(self):
        for code, text in {
            "kn": "ನಮಸ್ಕಾರ",
            "te": "నమస్కారం",
            "ta": "வணக்கம்",
            "ml": "നമസ്കാരം",
            "bn": "নমস্কার",
            "gu": "નમસ્તે",
            "pa": "ਸਤ ਸ੍ਰੀ ਅਕਾਲ",
            "or": "ନମସ୍କାର",
        }.items():
            self.assertEqual(validate_language(code, text), code)
            self.assertEqual(
                validate_language(code + "+en", text + " hello"),
                "+".join(sorted([code, "en"])),
            )
        self.assertEqual(validate_language("en+hi", "नमस्ते hello"), "hinglish")
        for label in ["te", "kn+en", "kn+kn", "xx"]:
            with self.assertRaises(ValueError):
                validate_language(label, "ನಮಸ್ಕಾರ")

    def test_bad_labels(self):
        for changes, reason in [
            ({"speaker": " S0 "}, "multiple splits"),
            ({"consent": False}, "consent"),
            ({"permitted_uses": ""}, "permitted_uses"),
            ({"language": "hinglish"}, "scripts"),
            ({"path": "../private.wav"}, "relative"),
            ({"split": "dev"}, "Expected train"),
        ]:
            with self.subTest(changes=changes):
                original = self.rows[1]
                self.rows[1] = original | changes
                with self.assertRaisesRegex(ValueError, ":2: .*" + reason):
                    self.prepare()
                self.assertFalse(self.output.exists())
                self.rows[1] = original

    def test_invalid_audio(self):
        self.write_audio("2.wav", 0)
        with self.assertRaisesRegex(ValueError, "Duplicate PCM"):
            self.prepare()
        self.write_audio("2.wav", 2, 24000)
        with self.assertRaisesRegex(ValueError, "16000"):
            self.prepare()
        self.write_audio("2.wav", 2)
        path = self.root / "2.wav"
        path.write_bytes(path.read_bytes()[:-2])
        with self.assertRaisesRegex(ValueError, "truncated"):
            self.prepare()

    def test_no_training_data(self):
        self.rows.pop(0)
        with self.assertRaisesRegex(ValueError, "No training"):
            self.prepare()
        self.assertFalse(self.output.exists())

    def test_stable_vocabulary(self):
        self.assertEqual(Tokenizer.fit(["ab", "ba"]), Tokenizer.fit(["ba", "ab"]))
        self.assertEqual(normalize("क़"), normalize("क़"))
        with self.assertRaises(ValueError):
            Tokenizer.fit(["abc"]).decode([0])

    def test_equivalent_unicode_speakers_cannot_cross_splits(self):
        self.rows[0]["speaker"] = "p\u00e9"
        self.rows[1]["speaker"] = "Pe\u0301"
        with self.assertRaisesRegex(ValueError, "multiple splits"):
            self.prepare()

    def test_absolute_path_rejected_before_resolution(self):
        self.rows[0]["path"] = str(self.root / "0.wav")
        with self.assertRaisesRegex(ValueError, "relative"):
            self.prepare()

    def test_release_quotas(self):
        from unittest.mock import patch

        for limit, value, reason in [
            ("MAX_RECORDS", 1, "count"),
            ("MAX_LABEL_BYTES", 10, "line size"),
            ("MAX_LABELS_BYTES", 10, "Labels file"),
            ("MAX_DATASET_BYTES", 20000, ":2: Dataset byte"),
            ("MAX_CLIP_SECONDS", 0, "duration"),
            ("MAX_WAV_BYTES", 100, "file size"),
        ]:
            with self.subTest(limit=limit), patch("speech_engine.data." + limit, value):
                with self.assertRaisesRegex(ValueError, reason):
                    self.prepare()
                self.assertFalse(self.output.exists())
