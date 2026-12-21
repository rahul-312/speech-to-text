"""Shared PCM16 mono wire format and local analysis parameters."""

import json
from pathlib import Path

_format = json.loads(
    Path(__file__).with_name("format.json").read_text(encoding="utf-8")
)
RATE = _format["sampleRate"]
CHUNK_MS = _format["chunkMs"]
BINS = _format["melBins"]
SAMPLE_BYTES = 2
SAMPLES_PER_CHUNK = RATE * CHUNK_MS // 1000
BYTES_PER_MS = RATE * SAMPLE_BYTES // 1000

WINDOW = RATE * 25 // 1000
HOP = RATE * 10 // 1000
FFT_SIZE = 512
