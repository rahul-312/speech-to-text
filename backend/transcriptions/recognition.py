"""Persist final segments and drain recognizer events independently of the socket."""

import asyncio
import logging
from contextlib import AsyncExitStack

from django.conf import settings
from django.utils import timezone

from . import transcriber
from .models import Evaluation, Segment, Transcription
from .session import AudioSession

log = logging.getLogger(__name__)
WRITE_TIMEOUT = 5


async def _protected_write(operation):
    """Finish a bounded persistence step before propagating caller cancellation."""

    async def write():
        async with asyncio.timeout(WRITE_TIMEOUT):
            return await operation

    task = asyncio.create_task(write())
    cancellation = None
    while not task.done():
        try:
            # wait() leaves the child running and does not raise its exception.
            await asyncio.wait({task})
        except asyncio.CancelledError as exc:
            cancellation = cancellation or exc

    try:
        result = task.result()
    except Exception as failure:
        if cancellation is None:
            raise
        log.exception("Persistence failed during recording cancellation")
        raise cancellation from failure
    if cancellation is not None:
        raise cancellation
    return result


class Recognition:
    def __init__(self, session: AudioSession, emit):
        self.session = session
        self.emit = emit
        self.seq = 0
        self.last_end = 0
        self.pending = ""
        self.item = None
        self.version = None

    async def _create(self, title, owner):
        self.item = await Transcription.objects.acreate(
            owner=owner,
            title=title or timezone.now().strftime("Recording %d %b %Y, %H:%M UTC"),
            status=Transcription.Status.RECORDING,
        )

    async def run(self, title, owner, language="auto"):
        status = Transcription.Status.INTERRUPTED
        try:
            title = title.strip()[:200] if isinstance(title, str) else ""
            async with AsyncExitStack() as stack:
                async with asyncio.timeout(15):
                    engine = await stack.enter_async_context(transcriber.open_transcriber(language))
                self.version = getattr(engine, "version", None)
                self.language = language
                await _protected_write(self._create(title, owner))
                await self.emit("ready", id=str(self.item.id), max_ms=settings.MAX_RECORDING_MS)
                if await self._stream(engine):
                    status = Transcription.Status.COMPLETED
        except asyncio.CancelledError:
            status = Transcription.Status.INTERRUPTED
            raise
        except transcriber.EngineUnavailable:
            await self.emit(
                "error",
                code="unavailable",
                message="Local model unavailable. Check the configured checkpoint and PyTorch.",
            )
        except Exception as exc:
            log.exception("Transcription failed")
            await self.emit("error", message=_friendly(exc))
        finally:
            self.session.stopping = True
            try:
                if self.session.aborted:
                    status = Transcription.Status.INTERRUPTED
                await _protected_write(self._finalize(status))
            except Exception:
                log.exception("Could not finalize transcription")
                status = Transcription.Status.INTERRUPTED
                await self.emit("error", message="Could not save the transcription.")

        if self.item:
            await self.emit("done", id=str(self.item.id), status=status)

    async def _stream(self, engine: transcriber.Recognizer) -> bool:
        """Run upload and download together. True when the user (or cap) ended it."""
        self.last_event = asyncio.get_running_loop().time()
        pump = asyncio.create_task(self.session.pump(engine))
        consume = asyncio.create_task(self._consume(engine))
        try:
            await asyncio.wait({pump, consume}, return_when=asyncio.FIRST_COMPLETED)
            if not pump.done():
                consume.result()  # raises the engine error, if there was one
                raise ConnectionError("Engine closed the session early")
            clean = pump.result()
            await self._flush(consume)
            if consume.done():
                consume.result()
            return clean
        finally:
            for task in (pump, consume):
                task.cancel()
            await asyncio.gather(pump, consume, return_exceptions=True)

    async def _consume(self, engine):
        async for kind, text in engine.events():
            self.last_event = asyncio.get_running_loop().time()
            if kind == "interim":
                self.pending = text
                await self.emit("interim", text=text)
            else:
                await self._save_final(text)

    async def _flush(self, consume):
        """After end-of-audio, wait for the last words to go quiet."""
        loop = asyncio.get_running_loop()
        started = self.last_event = loop.time()
        while not consume.done():
            now = loop.time()
            if (
                now - self.last_event >= settings.FLUSH_IDLE_SECONDS
                or now - started >= settings.FLUSH_MAX_SECONDS
            ):
                break
            await asyncio.wait({consume}, timeout=0.05)

    async def _save_final(self, text):
        text = text.strip()
        if not text:
            return
        self.pending = ""
        self.seq += 1
        end = self.session.audio_ms
        segment = await Segment.objects.acreate(
            transcription=self.item,
            seq=self.seq,
            text=text,
            original_text=text,
            start_ms=self.last_end,
            end_ms=end,
        )
        self.last_end = end
        await self.emit(
            "final",
            segment={"id": segment.id, "seq": segment.seq, "text": text},
        )

    async def _finalize(self, status):
        if self.item is None:
            return
        if self.pending:  # spoken but never finalized: keep it
            await self._save_final(self.pending)
        if self.version and status == Transcription.Status.COMPLETED:
            stopped = self.session.stop_time
            latency = (
                None if stopped is None
                else round((asyncio.get_running_loop().time() - stopped) * 1000)
            )
            await Evaluation.objects.acreate(
                transcription=self.item, model_version=self.version,
                language=self.language, latency_ms=latency,
            )
        await Transcription.objects.filter(pk=self.item.pk).aupdate(
            status=status, duration_ms=self.session.audio_ms, updated_at=timezone.now()
        )


def _friendly(exc) -> str:
    if isinstance(exc, TimeoutError):
        return "The transcription engine timed out"
    return "The transcription service stopped unexpectedly"
