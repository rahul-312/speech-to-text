"""Integration point for a future local streaming recognizer."""

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from typing import Literal, Protocol


class AudioSink(Protocol):
    async def send(self, pcm: bytes) -> None: ...
    async def finish(self) -> None: ...


class Recognizer(AudioSink, Protocol):
    def events(self) -> AsyncIterator[tuple[Literal["interim", "final"], str]]: ...


class EngineUnavailable(RuntimeError):
    pass


def open_transcriber() -> AbstractAsyncContextManager[Recognizer]:
    raise EngineUnavailable("Live transcription is unavailable.")
