import importlib.util
import json
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

if importlib.util.find_spec("torch"):
    import torch

    from .evaluation import check_parity, evaluate
    from .model import TinyCTC, greedy_ids
    from .streaming import EncoderStream, GreedyStream
    from .training import (
        Recordings,
        batch_loss,
        collate,
        learning_rate,
        prepare,
        reviewed,
        tones,
        train,
        validation_key,
    )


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

    def test_padded_batch_matches_individual_losses(self):
        data = [(torch.randn(n, 80), text) for n, text in [(13, "aa"), (124, "b")]]
        tokenizer, mean, std, _ = prepare(data)
        frames = torch.cat([x for x, _ in data])
        torch.testing.assert_close(mean, frames.mean(0))
        torch.testing.assert_close(std, frames.std(0, correction=0))
        model = TinyCTC(tokenizer.size)
        batch = collate(data, tokenizer, mean, std)
        batch[0][0, 13:] = 100
        loss = batch_loss(model, batch)
        individual = [
            batch_loss(model, collate([item], tokenizer, mean, std)) for item in data
        ]
        torch.testing.assert_close(loss, torch.stack(individual).mean())
        loss.backward()
        self.assertTrue(all(torch.isfinite(p.grad).all() for p in model.parameters()))

    def test_minibatch_resume_and_partial_batch(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "tiny.pt"
            other = Path(tmp) / "other.pt"
            data = [*tones(), (torch.randn(53, 80), "aa")]
            train(data, path, epochs=1, batch_size=2)
            with self.assertRaisesRegex(ValueError, "Incompatible"):
                train(data, path, epochs=1, batch_size=3, resume=True)
            result = train(data, path, epochs=1, batch_size=2, resume=True)
            self.assertEqual((result["epoch"], result["steps"]), (2, 4))
            train(data, other, epochs=2, batch_size=2)
            state = torch.load(path, weights_only=True)
            ref = torch.load(other, weights_only=True)
            torch.testing.assert_close(state["model"], ref["model"], rtol=0, atol=0)

    def test_cosine_resume(self):
        self.assertAlmostEqual(learning_rate(0, 4), 0.002)
        self.assertAlmostEqual(learning_rate(2, 4), 0.0011)
        self.assertAlmostEqual(learning_rate(6, 4), 0.0002)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "resume.pt"
            other = Path(tmp) / "all.pt"
            data = list(tones())
            train(data, path, epochs=2, decay_steps=4)
            with self.assertRaisesRegex(ValueError, "schedule"):
                train(data, path, epochs=1, resume=True, decay_steps=6)
            result = train(data, path, epochs=1, resume=True)
            self.assertAlmostEqual(result["lr"], 0.0011)
            train(data, other, epochs=3, decay_steps=4)
            torch.testing.assert_close(
                torch.load(path, weights_only=True)["model"],
                torch.load(other, weights_only=True)["model"],
                rtol=0,
                atol=0,
            )

    def test_best_checkpoint_survives_regression_and_resume(self):
        def metrics(words, chars):
            return {
                "hi": {
                    "words": 10,
                    "word_errors": words,
                    "characters": 40,
                    "character_errors": chars,
                }
            }

        pooled = {
            **metrics(2, 6),
            "en": {
                "words": 2,
                "word_errors": 1,
                "characters": 8,
                "character_errors": 6,
            },
        }
        self.assertEqual(validation_key(pooled), (0.25, 0.25))
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "speech_engine.training.validate",
                side_effect=[
                    metrics(4, 10),
                    metrics(4, 8),
                    metrics(5, 6),
                    metrics(3, 12),
                ],
            ),
        ):
            path = Path(tmp) / "tiny.pt"
            best = Path(tmp) / "tiny.best.pt"
            data = list(tones())
            held = Recordings(
                Path(tmp), [{"language": "hi", "normalized": "a", "pcm_sha256": "test"}]
            )
            train(data, path, epochs=3, validation=held)
            self.assertEqual(torch.load(best, weights_only=True)["epoch"], 2)
            self.assertEqual(torch.load(path, weights_only=True)["epoch"], 3)
            train(data, path, epochs=1, validation=held, resume=True)
            self.assertEqual(torch.load(best, weights_only=True)["epoch"], 4)
            held.rows[0]["normalized"] = "changed"
            with self.assertRaisesRegex(ValueError, "validation"):
                train(data, path, epochs=1, validation=held, resume=True)

    def test_over_two_minutes_and_epoch_validation(self):
        with tempfile.TemporaryDirectory() as tmp:
            labels = Path(tmp) / "labels.jsonl"
            rows = []
            for i in range(8):
                name = f"{i}.wav"
                with wave.open(str(labels.parent / name), "wb") as wav:
                    wav.setparams((1, 2, 16000, 0, "NONE", ""))
                    wav.writeframes(bytes((i, 0)) * 16000 * (18 if i < 7 else 1))
                rows.append(
                    {
                        "path": name,
                        "split": "train" if i < 7 else "validation",
                        "speaker": f"speaker{i}",
                        "source": "fixture",
                        "permitted_uses": "test",
                        "consent": True,
                        "language": "en",
                        "text": "a" if i < 7 else "z",
                    }
                )
            labels.write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
            selected = []
            data = reviewed(labels, evaluation_rows=selected)
            reports = []
            path = Path(tmp) / "long.pt"
            train(
                data,
                path,
                epochs=2,
                batch_size=3,
                report=reports.append,
                validation=Recordings(data.root, selected),
            )
            self.assertEqual([r["steps"] for r in reports], [3, 6])
            for report in reports:
                metrics = report["validation"]["en"]
                self.assertEqual(metrics["clips"], 1)
                self.assertIn("cer", metrics)
                self.assertIn("wer", metrics)
            self.assertEqual(torch.load(path, weights_only=True)["characters"], "a")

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
