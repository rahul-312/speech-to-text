import asyncio
import json
import logging

from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings

from .feature_preview import FeaturePreview
from .permissions import passcode_ok
from .recognition import Recognition
from .session import AudioSession

log = logging.getLogger(__name__)
PREVIEW_CLOSE_TIMEOUT = 2.0


class TranscribeConsumer(AsyncWebsocketConsumer):
    """Client: start(JSON), audio(binary), stop(JSON).
    Server: ready, features (preview) or interim/final, limit, error, done."""

    active = 0  # single process, so a class counter is enough

    async def connect(self):
        self.runner = None
        self.preview = False
        self.session = AudioSession(self._emit)
        self.peer_closed = asyncio.Event()
        await self.accept()

    async def receive(self, text_data=None, bytes_data=None):
        if self.session.stopping or self.peer_closed.is_set():
            return
        if bytes_data is not None:
            if self.runner:
                await self.session.push(bytes_data)
            return
        try:
            message = json.loads(text_data or "")
            kind = message["type"]
        except (ValueError, TypeError, KeyError):
            await self._emit("error", message="Malformed message")
            return
        if kind == "start" and self.runner is None:
            await self._on_start(message)
        elif kind == "stop" and self.runner:
            await self.session.stop()
        elif kind == "pause" and self.preview:
            await self.session.pause()

    async def _on_start(self, message):
        if not passcode_ok(message.get("passcode", "")):
            await self._emit("error", message="Invalid passcode", code="passcode")
            self.session.stopping = True
            await self.close(code=4401)
            return
        preview = message.get("mode") == "features"
        if preview and not settings.ENABLE_FEATURE_PREVIEW:
            await self._emit("error", message="Microphone testing is disabled.")
            self.session.stopping = True
            await self.close(code=4403)
            return
        cls = TranscribeConsumer
        if cls.active >= settings.MAX_CONCURRENT_RECORDINGS:
            await self._emit("error", message="Server is busy, try again shortly")
            self.session.stopping = True
            await self.close(code=4429)
            return
        cls.active += 1
        self.preview = preview
        self.runner = asyncio.create_task(self._run(message.get("title")))

    async def disconnect(self, code):
        self.peer_closed.set()
        if self.runner and not self.runner.done():
            await self.session.stop(abort=True)
            await self.runner

    async def _run(self, title):
        completed = False
        try:
            if self.preview:
                await self._emit("ready", id=None, max_ms=settings.MAX_RECORDING_MS)
                clean = await self.session.pump(FeaturePreview(self._emit))
                await self._emit("done", id=None, status="completed" if clean else "interrupted")
                completed = True
            else:
                await Recognition(self.session, self._emit).run(title)
        except Exception:
            log.exception("Audio session failed")
            await self._emit("error", message="Audio processing failed.")
        finally:
            self.session.stopping = True
            TranscribeConsumer.active -= 1
        if completed and not self.peer_closed.is_set():
            # Daphne aborts TCP after a server-initiated close on Windows.
            # Let the client close after receiving the final feature update.
            try:
                await asyncio.wait_for(self.peer_closed.wait(), PREVIEW_CLOSE_TIMEOUT)
            except TimeoutError:
                pass
        if not self.peer_closed.is_set():
            await self.close()

    async def _emit(self, kind, **data):
        if self.peer_closed.is_set():
            return
        try:
            await self.send(text_data=json.dumps({"type": kind, **data}, ensure_ascii=False))
        except Exception:
            self.peer_closed.set()
