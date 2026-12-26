import asyncio
import json
import logging
import uuid

from channels.auth import get_user
from channels.generic.websocket import AsyncWebsocketConsumer
from django.conf import settings
from django.contrib.sessions.backends.db import SessionStore

from . import slots
from .feature_preview import FeaturePreview
from .recognition import Recognition
from .session import AudioSession

log = logging.getLogger(__name__)
PREVIEW_CLOSE_TIMEOUT = 2.0
START_TIMEOUT = 15
MAX_CONTROL_CHARS = 8192


class Admission:
    """Per-event-loop counters. Check and reserve without yielding."""

    def __init__(self):
        self.active = self.pending = 0

    def reserve(self, *, pending):
        if pending:
            if self.pending >= settings.MAX_PENDING_SOCKETS:
                return False
            self.pending += 1
        else:
            if self.active >= settings.MAX_CONCURRENT_RECORDINGS:
                return False
            self.active += 1
        return True


admission = Admission()


def valid_control(message):
    if not isinstance(message, dict):
        return False
    kind = message.get("type")
    if kind in ("stop", "pause"):
        return len(message) == 1
    if kind != "start" or message.keys() - {"type", "mode", "title", "language"}:
        return False
    title = message.get("title", "")
    return (
        message.get("mode", "transcribe") in ("features", "transcribe")
        and message.get("language", "auto") in ("auto", "hi", "en")
        and isinstance(title, str)
        and len(title) <= 200
        and "\0" not in title
        and not any(0xD800 <= ord(char) <= 0xDFFF for char in title)
    )


class TranscribeConsumer(AsyncWebsocketConsumer):
    """Client: start(JSON), audio(binary), stop(JSON).
    Server: ready, features (preview) or interim/final, limit, error, done."""

    pending = False
    reserved = False
    runner = None

    def _release_pending(self):
        if self.pending:
            self.pending = False
            admission.pending -= 1

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._release_pending()
            if hasattr(self, "start_timer"):
                self.start_timer.cancel()
            if self.runner:
                self.runner.cancel()
                await asyncio.gather(self.runner, return_exceptions=True)
            self._release_active()

    async def connect(self):
        if settings.SECURE_SSL_REDIRECT and self.scope.get("scheme") != "wss":
            await self.close(code=4403)
            return
        if not self.scope.get("user") or not self.scope["user"].is_authenticated:
            await self.close(code=4401)
            return
        if not admission.reserve(pending=True):
            await self.close(code=4429)
            return
        self.pending = True
        self.invalid = 0
        self.preview = False
        self.session = AudioSession(self._emit)
        self.peer_closed = asyncio.Event()
        await self.accept()
        self.start_timer = asyncio.create_task(self._expire_start())

    async def _expire_start(self):
        await asyncio.sleep(START_TIMEOUT)
        if self.runner is None and not self.session.stopping:
            self.session.stopping = True
            self._release_pending()
            await self.close(code=4408)

    async def receive(self, text_data=None, bytes_data=None):
        if not hasattr(self, "session") or self.session.stopping or self.peer_closed.is_set():
            return
        if bytes_data is not None:
            if self.runner:
                await self.session.push(bytes_data)
            return
        try:
            if not text_data or len(text_data) > MAX_CONTROL_CHARS:
                raise ValueError
            message = json.loads(text_data)
            if not valid_control(message):
                raise ValueError
            kind = message["type"]
        except (ValueError, TypeError, KeyError, RecursionError):
            self.invalid += 1
            await self._emit("error", message="Malformed message")
            if self.invalid >= 3:
                self._release_pending()
                await self.session.stop(abort=True)
                self.peer_closed.set()
                await self.close(code=4400)
            return
        if kind == "start" and self.runner is None:
            self.start_timer.cancel()
            self._release_pending()
            await self._on_start(message)
        elif kind == "stop" and self.runner:
            await self.session.stop()
        elif kind == "pause" and self.preview:
            await self.session.pause()

    async def _on_start(self, message):
        preview = message.get("mode") == "features"
        if preview and not settings.ENABLE_FEATURE_PREVIEW:
            await self._emit("error", message="Microphone testing is disabled.")
            self.session.stopping = True
            await self.close(code=4403)
            return
        if not admission.reserve(pending=False):
            await self._emit("error", message="Server is busy, try again shortly")
            self.session.stopping = True
            await self.close(code=4429)
            return
        self.reserved = True
        self.preview = preview
        self.language = message.get("language", "auto")
        self.runner = asyncio.create_task(self._run(message.get("title")))

    def _release_active(self):
        if self.reserved:
            self.reserved = False
            admission.active -= 1

    async def disconnect(self, code):
        if not hasattr(self, "start_timer"):
            return
        self.start_timer.cancel()
        self.peer_closed.set()
        if self.runner and not self.runner.done():
            await self.session.stop(abort=True)
            await self.runner

    async def _monitor(self, token):
        try:
            while True:
                await asyncio.sleep(slots.RENEW_SECONDS)
                async with asyncio.timeout(10):
                    session = self.scope.get("session")
                    if session is not None:
                        user = await get_user({"session": SessionStore(session.session_key)})
                        if user.pk != self.scope["user"].pk:
                            await self._emit("error", code="session", message="Session expired.")
                            break
                    if not await slots.renew(token):
                        break
        except Exception:
            log.exception("Recording lease renewal failed")
        self.runner.cancel()

    async def _run(self, title):
        token = uuid.uuid4()
        monitor = None
        try:
            if not await slots.acquire(token):
                await self._emit("error", message="Server is busy, try again shortly")
                await self.close(code=4429)
                return
            monitor = asyncio.create_task(self._monitor(token))
            await self._process(title)
        except asyncio.CancelledError:
            if not self.peer_closed.is_set():
                await self.close(code=4401)
        except Exception:
            log.exception("Recording admission failed")
            if not self.peer_closed.is_set():
                await self.close(code=1011)
        finally:
            self.session.stopping = True
            self._release_active()
            if monitor:
                monitor.cancel()
                await asyncio.gather(monitor, return_exceptions=True)
                await slots.release(token)

    async def _process(self, title):
        completed = False
        try:
            if self.preview:
                await self._emit("ready", id=None, max_ms=settings.MAX_RECORDING_MS)
                preview = FeaturePreview(self._emit, self.session)
                clean = await self.session.pump(preview)
                await self._emit(
                    "done",
                    id=None,
                    status="completed" if clean else "interrupted",
                    samples=preview.samples,
                    peak_queue=self.session.peak_depth,
                    max_send_ms=round(self.session.max_send_ms, 3),
                )
                completed = True
            else:
                await Recognition(self.session, self._emit).run(
                    title, self.scope["user"], self.language
                )
        except Exception:
            log.exception("Audio session failed")
            await self._emit("error", message="Audio processing failed.")
        finally:
            self.session.stopping = True
            self._release_active()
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
