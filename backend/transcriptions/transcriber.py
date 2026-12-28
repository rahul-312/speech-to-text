"""Local CPU recognition with an independent decoder per WebSocket."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal, Protocol

from django.conf import settings

log = logging.getLogger(__name__)


class AudioSink(Protocol):
    async def send(self, pcm: bytes) -> None: ...
    async def finish(self) -> None: ...


class Recognizer(AudioSink, Protocol):
    def events(self) -> AsyncIterator[tuple[Literal["interim", "final"], str]]: ...


class EngineUnavailable(RuntimeError):
    pass


class LocalRecognizer:
    def __init__(self, decoder):
        self.decoder = decoder
        self.queue = asyncio.Queue(maxsize=32)

    async def send(self, pcm):
        for event in await asyncio.to_thread(self.decoder.push, pcm):
            await self.queue.put(event)

    async def finish(self):
        await self.send(None)
        await self.queue.put(None)

    async def events(self):
        while (event := await self.queue.get()) is not None:
            yield event


def checkpoint_for(language):
    if language == "hi" and settings.ASR_HINDI_CHECKPOINT:
        return settings.ASR_HINDI_CHECKPOINT
    return settings.ASR_CHECKPOINT


def load_decoder(language="auto"):
    from speech_engine.live import LiveDecoder

    return LiveDecoder(settings.PROJECT_DIR / checkpoint_for(language), language)


@asynccontextmanager
async def open_transcriber(language="auto"):
    if not checkpoint_for(language):
        raise EngineUnavailable("Missing checkpoint")
    try:
        decoder = await asyncio.to_thread(load_decoder, language)
    except Exception as exc:
        log.exception("Could not load local transcription model")
        raise EngineUnavailable("Could not load checkpoint") from exc
    yield LocalRecognizer(decoder)
