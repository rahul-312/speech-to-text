"""Local CPU recognition with an independent decoder per WebSocket."""

import asyncio
import hashlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import lru_cache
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


@lru_cache(maxsize=8)
def model_version(path, modified_ns):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return f"{path.stem[:140]} · {digest[:12]}"


def load_decoder(language="auto"):
    from speech_engine.live import LiveDecoder

    path = settings.PROJECT_DIR / checkpoint_for(language)
    decoder = LiveDecoder(path, language)
    decoder.version = model_version(path, path.stat().st_mtime_ns)
    return decoder


@asynccontextmanager
async def open_transcriber(language="auto"):
    if not checkpoint_for(language):
        raise EngineUnavailable("Missing checkpoint")
    try:
        decoder = await asyncio.to_thread(load_decoder, language)
    except Exception as exc:
        log.exception("Could not load local transcription model")
        raise EngineUnavailable("Could not load checkpoint") from exc
    recognizer = LocalRecognizer(decoder)
    recognizer.version = decoder.version
    yield recognizer
