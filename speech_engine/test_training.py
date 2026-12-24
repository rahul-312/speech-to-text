import importlib.util
import json
import tempfile
import unittest
import wave
from pathlib import Path

if importlib.util.find_spec("torch"):
    import torch

    from .evaluation import check_parity, evaluate
    from .model import TinyCTC, greedy_ids
    from .streaming import EncoderStream, GreedyStream
    from .training import prepare, reviewed, tones, train


@unittest.skipUnless(
    importlib.util.find_spec("torch"), "Optional CPU training environment"
)
class TrainingTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(torch.set_num_threads, torch.get_num_threads())
        torch.set_num_threads(1)

    def test_causal_prefix(self):
        model = TinyCTC(10)
        x = torch.randn(1, 137, 80)
        y = model(x)
        self.assertEqual(y.shape, (1, 35, 10))
        x[:, 99:] += 50
        torch.testing.assert_close(y[:, :25], model(x)[:, :25])
        torch.testing.assert_close(y[:, :25], model(x[:, :99]), atol=1e-5, rtol=1e-5)

    def test_ctc_repeat_and_blank(self):
        path = torch.tensor([1, 1, 0, 1, 2, 2, 0])
        self.assertEqual(greedy_ids(torch.eye(3)[path]), [1, 1, 2])
        decoder = GreedyStream()
        self.assertEqual(
            [token for x in torch.eye(3)[path].split(1) for token in decoder.push(x)],
            [1, 1, 2],
        )
        with self.assertRaisesRegex(ValueError, "Insufficient"):
            prepare([(torch.ones(8, 80), "aa")])

    def test_cached_stream_matches_full_encoder(self):
        model = TinyCTC(10).eval()
        for length in (1, 16, 321, 463):
            x = torch.randn(length, 80)
            stream = EncoderStream(model)
            outputs = []
            for frames in x.split(10):
                outputs.append(stream.push(frames))
                self.assertLess(len(stream.pending), 16)
                for state in stream.cache:
                    if state:
                        self.assertLessEqual(state["key"].size(2), 16)
                        self.assertLessEqual(state["conv"].size(2), 6)
            outputs.append(stream.push(x[:0], final=True))
            self.assertFalse(stream.cache)
            with self.assertRaisesRegex(ValueError, "finished"):
                stream.push(x)
            torch.testing.assert_close(
                torch.cat(outputs), model(x[None])[0], atol=1e-5, rtol=1e-5
            )

    def test_cache_verification_detects_drift_and_decoder_errors(self):
        logits = torch.eye(3)
        with self.assertRaisesRegex(ValueError, "shapes"):
            check_parity(logits[:-1], logits, [1, 2])
        with self.assertRaisesRegex(ValueError, "logits"):
            check_parity(logits + 0.1, logits, [1, 2])
        with self.assertRaisesRegex(ValueError, "token"):
            check_parity(logits, logits, [1])

    def test_held_out_audio_and_text_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            labels = Path(tmp) / "labels.jsonl"
            rows = []
            for index, split in enumerate(("train", "validation")):
                name = f"{index}.wav"
                with wave.open(str(labels.parent / name), "wb") as wav:
                    wav.setparams((1, 2, 16000, 0, "NONE", ""))
                    wav.writeframes(bytes((index, index)) * 8000)
                rows.append(
                    {
                        "path": name,
                        "split": split,
                        "speaker": split,
                        "source": "fixture",
                        "permitted_uses": "test",
                        "consent": True,
                        "language": "en",
                        "text": "ab"[index],
                    }
                )
            labels.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            examples = list(reviewed(labels))
            self.assertEqual(len(examples), 1)
            tokenizer, mean, *_ = prepare(examples)
            self.assertEqual(tokenizer.characters, "a")
            torch.testing.assert_close(mean, examples[0][0].mean(0))
            checkpoint = Path(tmp) / "pilot.pt"
            train(examples, checkpoint, 1)
            result = evaluate(checkpoint, labels)
            self.assertNotIn("cache_parity", result)
            verified = evaluate(checkpoint, labels, verify_cache=True)
            self.assertEqual(verified.pop("cache_parity")["clips"], 1)
            self.assertEqual(result, verified)
            self.assertEqual(result["split"], "validation")
            self.assertEqual(result["metrics"]["en"]["clips"], 1)
            rows[0]["text"] = "z"
            labels.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Checkpoint"):
                evaluate(checkpoint, labels)
            rows[0]["consent"] = None
            labels.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "consent"):
                list(reviewed(labels))

    def test_resume_and_batch_identity(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.pt"
            other = Path(tmp) / "other.pt"
            data = list(tones())
            train(data, path, 1)
            with self.assertRaisesRegex(ValueError, "Incompatible"):
                train(data[::-1], path, 1, resume=True)
            self.assertEqual(train(data, path, 1, resume=True)["steps"], 2)
            train(data, other, 2)
            state = torch.load(path, weights_only=True)
            ref = torch.load(other, weights_only=True)
            torch.testing.assert_close(state["model"], ref["model"], rtol=0, atol=0)
            self.assertEqual(state["std"].shape, (80,))
            self.assertTrue((state["std"] > 0).all())
