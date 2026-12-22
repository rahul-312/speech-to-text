import io
import tarfile
import tempfile
import unittest
import wave
from pathlib import Path

from scripts.stage_hindi import convert, stage


class HindiTests(unittest.TestCase):
    def test_bad_checksum(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "dev.tar.gz").write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "Checksum"):
                stage(root)
            self.assertFalse((root / "pilot").exists())

    def test_review_flags_and_mismatched_length(self):
        try:
            import soundfile  # noqa: F401
        except ImportError:
            self.skipTest("Optional soundfile unavailable")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "audio").mkdir()
            raw = io.BytesIO()
            with wave.open(raw, "wb") as wav:
                wav.setparams((1, 2, 16000, 0, "NONE", ""))
                wav.writeframes(b"\x00\x80" * 800)
            with tarfile.open(root / "dev.tar.gz", "w:gz") as archive:
                info = tarfile.TarInfo("dev/1.wav")
                info.size = raw.tell()
                raw.seek(0)
                archive.addfile(info, raw)
            labels = root / "dev.tsv"
            line = "1\t1.wav\tकल meeting\t_\t_\t800\t_"
            labels.write_text(line, encoding="utf-8")
            (row,) = convert(root, root)
            self.assertEqual(row["flags"], ["full_scale", "check_scripts"])
            self.assertIsNone(row["speaker"])
            self.assertIsNone(row["consent"])
            self.assertEqual(row["split"], "validation")
            labels.write_text(line.replace("800", "900"), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Unexpected samples"):
                list(convert(root, root))
