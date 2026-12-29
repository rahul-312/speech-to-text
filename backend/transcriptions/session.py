"""Per-session audio buffering, backpressure and recording limits."""

import asyncio

from django.conf import settings
from speech_engine.config import BYTES_PER_MS, SAMPLE_BYTES

from .transcriber import AudioSink

MAX_CHUNK_BYTES = 2_000 * BYTES_PER_MS
STOP = object()
PAUSE = object()


class AudioSession:
    def __init__(self, emit):
        self.emit = emit
        self.capacity = settings.AUDIO_QUEUE_SIZE
        self.queue = asyncio.Queue(self.capacity + 1)  # Reserve room for Stop.
        self.peak_depth = 0
        self.max_send_ms = 0.0
        self.audio_ms = 0
        self.stopping = False
        self.stop_time = None
        self.aborted = False

    async def stop(self, *, abort=False):
        self.aborted |= abort
        if not self.stopping:
            self.stop_time = asyncio.get_running_loop().time()
            self.stopping = True
            self.queue.put_nowait(STOP)

    async def pause(self):
        if not self.stopping:
            await self._enqueue(PAUSE)

    async def push(self, data):
        if self.stopping:
            return
        if not data or len(data) > MAX_CHUNK_BYTES or len(data) % SAMPLE_BYTES:
            await self.emit("error", message="Invalid audio chunk")
            return
        await self._enqueue(data)

    async def _enqueue(self, item):
        if self.queue.qsize() < self.capacity:
            self.queue.put_nowait(item)
            self.peak_depth = max(self.peak_depth, self.queue.qsize())
        else:
            await self.emit("error", message="Audio processing fell too far behind")
            await self.stop(abort=True)

    async def pump(self, engine: AudioSink) -> bool:
        deadline = asyncio.get_running_loop().time() + settings.MAX_RECORDING_MS / 1000
        remaining = settings.MAX_RECORDING_MS * BYTES_PER_MS
        clean = True
        paused = False
        while True:
            now = asyncio.get_running_loop().time()
            if now >= deadline:
                await self.emit("limit")
                break
            idle = now + settings.AUDIO_IDLE_SECONDS
            try:
                async with asyncio.timeout_at(deadline if paused else min(idle, deadline)):
                    item = await self.queue.get()
            except TimeoutError:
                if paused or deadline <= idle:
                    await self.emit("limit")
                    break
                await self.emit("error", message="No audio received")
                clean = False
                break
            if item is STOP:
                break
            paused = item is PAUSE
            if paused:
                continue
            item = item[:remaining]
            loop = asyncio.get_running_loop()
            started = loop.time()
            async with asyncio.timeout(settings.AUDIO_IO_TIMEOUT):
                await engine.send(item)
            self.max_send_ms = max(self.max_send_ms, (loop.time() - started) * 1000)
            remaining -= len(item)
            self.audio_ms = settings.MAX_RECORDING_MS - remaining // BYTES_PER_MS
            if not remaining or asyncio.get_running_loop().time() >= deadline:
                await self.emit("limit")
                break
        if self.stop_time is None:
            self.stop_time = asyncio.get_running_loop().time()
        self.stopping = True
        async with asyncio.timeout(settings.AUDIO_IO_TIMEOUT):
            await engine.finish()
        return clean and not self.aborted
