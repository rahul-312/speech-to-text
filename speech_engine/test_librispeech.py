import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import stage_librispeech as pilot


def fixture(missing=False):
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w:gz") as archive:
        for speaker in range(5):
            entries = {}
            lines = []
            for index in range(4):
                key = f"{speaker}-1-{index}"
                entries[key + ".flac"] = key.encode()
                if not missing or index:
                    lines.append(f"{key} READ THIS")
            entries["chapter.trans.txt"] = "\n".join(lines).encode()
            for name in sorted(entries, reverse=bool(speaker % 2)):
                info = tarfile.TarInfo("chapter/" + name)
                info.size = len(entries[name])
                archive.addfile(info, io.BytesIO(entries[name]))
    stream.seek(0)
    return stream


class PilotTests(unittest.TestCase):
    def test_speaker_splits_and_pairing_in_either_order(self):
        clips = list(pilot.select_clips(fixture()))
        self.assertEqual(len(clips), 20)
        for key, speaker, split, text, data in clips:
            self.assertEqual(key.encode(), data)
            self.assertEqual(text, "READ THIS")
            self.assertEqual(split, pilot.SPLITS[int(speaker)])

    def test_missing_transcript(self):
        with self.assertRaisesRegex(ValueError, "Missing label"):
            list(pilot.select_clips(fixture(missing=True)))

    def test_checksum(self):
        with (
            patch.object(pilot.urllib.request, "urlopen", return_value=fixture()),
            self.assertRaisesRegex(ValueError, "checksum"),
        ):
            pilot.download()

    def test_duplicate_pcm_cannot_publish(self):
        try:
            import soundfile as sf
        except ImportError:
            self.skipTest("Optional FLAC reader unavailable")
        import numpy as np

        audio = io.BytesIO()
        sf.write(audio, np.arange(8000, dtype=np.int16), 16000, format="FLAC")
        clips = [
            (f"{i}-1-0", str(i), "train", "READ THIS", audio.getvalue())
            for i in range(2)
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(pilot, "download", return_value=clips),
        ):
            output = Path(tmp) / "sample"
            with self.assertRaisesRegex(ValueError, "Duplicate audio"):
                pilot.stage(output)
            self.assertFalse(output.exists())
