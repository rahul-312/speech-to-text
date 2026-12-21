import asyncio
from time import perf_counter

from speech_engine.audio import FeatureStream
from speech_engine.config import SAMPLE_BYTES


class FeaturePreview:
    """One ephemeral feature stream per socket. Only send summaries back."""

    def __init__(self, emit):
        self.emit = emit
        self.stream = FeatureStream()
        self.samples = 0
        self.frames = 0
        self.compute_ms = 0.0
        self.bands = []

    def _process(self, pcm):
        start = perf_counter()
        batch = self.stream.finish() if pcm is None else self.stream.push(pcm)
        self.compute_ms += (perf_counter() - start) * 1000
        self.frames += len(batch)
        if len(batch):
            self.bands = batch.max(axis=0).tolist()

    async def send(self, pcm):
        self.samples += len(pcm) // SAMPLE_BYTES
        await self._update(pcm)

    async def finish(self):
        await self._update(None)

    async def _update(self, pcm):
        await asyncio.to_thread(self._process, pcm)
        await self.emit(
            "features",
            samples=self.samples,
            frames=self.frames,
            compute_ms=round(self.compute_ms, 3),
            bands=self.bands,
        )
