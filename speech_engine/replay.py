"""Replay a local PCM WAV at microphone speed."""

import argparse
import time
import wave

from .audio import FeatureStream
from .config import RATE, SAMPLE_BYTES, SAMPLES_PER_CHUNK


def replay(path: str, *, fast=False, verbose=False):
    with wave.open(path, "rb") as wav:
        if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (
            1,
            SAMPLE_BYTES,
            RATE,
        ):
            raise ValueError("Expected mono 16 kHz 16-bit PCM WAV")

        stream = FeatureStream()
        samples = frames = messages = 0
        processing = 0.0
        start = time.perf_counter()
        while pcm := wav.readframes(SAMPLES_PER_CHUNK):
            samples += len(pcm) // SAMPLE_BYTES
            deadline = start + samples / RATE
            delay = deadline - time.perf_counter()
            if not fast and delay > 0:
                time.sleep(delay)
            before = time.perf_counter()
            batch = stream.push(pcm)
            elapsed = time.perf_counter() - before
            processing += elapsed
            frames += len(batch)
            messages += 1
            if verbose:
                print(
                    f"audio_ms={samples * 1000 / RATE:.2f} frames={len(batch)} "
                    f"compute_ms={elapsed * 1000:.3f}"
                )
        if not samples:
            raise ValueError("Empty WAV data")
        if samples != wav.getnframes():
            raise ValueError("Truncated WAV data")
        before = time.perf_counter()
        tail = stream.finish()
        processing += time.perf_counter() - before
        frames += len(tail)
        wall = time.perf_counter() - start
        print(
            f"samples={samples} messages={messages} frames={frames} "
            f"flush_frames={len(tail)} audio_s={samples / RATE:.4f} "
            f"wall_s={wall:.4f} compute_ms={processing * 1000:.3f}"
        )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav")
    parser.add_argument("--fast", action="store_true", help="Skip playback delays")
    parser.add_argument("--verbose", action="store_true", help="Show each message")
    args = parser.parse_args()
    try:
        replay(args.wav, fast=args.fast, verbose=args.verbose)
    except (OSError, EOFError, wave.Error, ValueError) as error:
        parser.error(str(error) or "Invalid WAV header")
