import asyncio
import contextlib
import json
import wave

import pytest
from channels.testing import WebsocketCommunicator
from django.contrib.auth.models import User

from transcriptions import transcriber
from transcriptions.consumers import TranscribeConsumer, admission
from transcriptions.models import Transcription

pytestmark = pytest.mark.django_db(transaction=True)
CHUNK = b"\0" * 3200  # 100 ms


class FakeEngine:
    """First chunk gives interim+final; finish gives an unfinalized interim."""

    fail = False

    def __init__(self):
        self.out = asyncio.Queue()
        self.sent = 0

    async def send(self, _pcm):
        self.sent += 1
        if self.fail:
            await self.out.put(RuntimeError("stream failed"))
        elif self.sent == 1:
            await self.out.put(("interim", "नमस्ते"))
            await self.out.put(("final", "नमस्ते world "))

    async def finish(self):
        await self.out.put(("interim", "last words"))

    async def events(self):
        while True:
            event = await self.out.get()
            if isinstance(event, Exception):
                raise event
            yield event


@pytest.fixture
def engine(monkeypatch, settings):
    settings.FLUSH_IDLE_SECONDS = 0.2
    admission.active = 0
    holder = FakeEngine

    @contextlib.asynccontextmanager
    async def fake_open(language="auto"):
        yield holder()

    monkeypatch.setattr(transcriber, "open_transcriber", fake_open)
    return holder


async def socket():
    user, _ = await User.objects.aget_or_create(username="listener")
    ws = WebsocketCommunicator(TranscribeConsumer.as_asgi(), "/ws/transcribe")
    ws.scope["user"] = user
    return ws


async def start(**options):
    ws = await socket()
    assert (await ws.connect())[0]
    await ws.send_json_to({"type": "start", "title": "T", **options})
    return ws


async def until(ws, kind):
    seen = []
    while True:
        message = await ws.receive_json_from(timeout=5)
        seen.append(message)
        if message["type"] == kind:
            return seen


async def test_happy_path_saves_finals_and_trailing_interim(engine):
    ws = await start()
    await until(ws, "ready")
    await ws.send_to(bytes_data=CHUNK)
    await until(ws, "final")
    await ws.send_to(bytes_data=CHUNK)
    await ws.send_json_to({"type": "stop"})
    assert (await until(ws, "done"))[-1]["status"] == "completed"
    item = await Transcription.objects.aget()
    assert item.owner_id == (await User.objects.aget()).pk
    assert item.status == "completed" and item.duration_ms == 200
    segments = [(s.seq, s.text) async for s in item.segments.all()]
    assert segments == [(1, "नमस्ते world"), (2, "last words")]
    assert admission.active == 0


def test_hindi_checkpoint_is_optional_and_language_specific(settings):
    settings.ASR_CHECKPOINT = "mixed.pt"
    assert transcriber.checkpoint_for("hi") == "mixed.pt"
    settings.ASR_HINDI_CHECKPOINT = "hindi.pt"
    assert transcriber.checkpoint_for("hi") == "hindi.pt"
    assert transcriber.checkpoint_for("auto") == "mixed.pt"
    assert transcriber.checkpoint_for("en") == "mixed.pt"


async def test_disabled_engine_creates_no_recording(settings):
    ws = await start()
    assert (await ws.receive_json_from())["code"] == "unavailable"
    assert (await ws.receive_output())["type"] == "websocket.close"
    await ws.disconnect()
    assert await Transcription.objects.acount() == 0
    assert admission.active == 0


@pytest.mark.parametrize("language", ["auto", "hi"])
async def test_local_model_replay_and_history(settings, language):
    root = settings.PROJECT_DIR / "asr_artifacts"
    if language == "hi":
        bundle = root / "recognizer-epoch-8.pt"
        labels = root / "iv-hi-pilot" / "diagnostic.jsonl"
        if not bundle.exists() or not labels.exists():
            pytest.skip("Optional Hindi checkpoint and recordings")
        rows = map(json.loads, labels.read_bytes().splitlines())
        audio_path = labels.parent / next(r["path"] for r in rows if r["split"] == "validation")
        settings.ASR_HINDI_CHECKPOINT = str(bundle)
    else:
        bundle = root / "mixed" / "recognizer.pt"
        if not bundle.exists():
            pytest.skip("Optional local mixed-language checkpoint")
        audio_path = root / "mixed" / "mixed-0.wav"
        settings.ASR_CHECKPOINT = str(bundle)
    ws = await start(mode="transcribe", language=language)
    ready = await until(ws, "ready")
    with wave.open(str(audio_path)) as wav:
        while audio := wav.readframes(1600):
            await ws.send_to(bytes_data=audio)
    await ws.send_json_to({"type": "stop"})
    messages = await until(ws, "done")
    await ws.disconnect()
    assert any(m["type"] == "interim" for m in messages)
    segments = [m["segment"]["text"] for m in messages if m["type"] == "final"]
    assert segments and messages[-1]["status"] == "completed"
    item = await Transcription.objects.aget(pk=ready[-1]["id"])
    assert item.owner_id == ws.scope["user"].pk
    from transcriptions.models import Evaluation

    evaluation = await Evaluation.objects.aget(pk=item.pk)
    assert evaluation.language == language and evaluation.latency_ms >= 0
    assert evaluation.model_version.startswith(bundle.stem)
    assert [s.text async for s in item.segments.order_by("seq")] == segments


async def test_preview_isolated_streams_stop_and_disconnect(settings):
    settings.ENABLE_FEATURE_PREVIEW = True
    first = await start(mode="features")
    second = await start(mode="features")
    for ws in (first, second):
        assert (await until(ws, "ready"))[-1]["id"] is None
    await first.send_to(bytes_data=CHUNK)
    event = await first.receive_json_from()
    assert event["type"] == "features"
    assert event["samples"] == 1600 and event["frames"] == 8
    assert len(event["bands"]) == 80 and max(event["bands"]) < -20
    await second.send_to(bytes_data=b"\xff\x7f" * 400)
    other = await second.receive_json_from()
    assert other["samples"] == 400 and other["frames"] == 1
    assert max(other["bands"]) > 0
    await second.disconnect()
    await first.send_to(bytes_data=b"\x01\x00")
    await first.send_json_to({"type": "stop"})
    events = await until(first, "done")
    assert [e["frames"] for e in events[:-1]] == [8, 9]
    assert events[-2]["samples"] == 1601
    assert events[-1]["status"] == "completed"
    assert await first.receive_nothing(timeout=0.05)
    await first.disconnect()
    assert await Transcription.objects.acount() == 0
    assert admission.active == 0


async def test_preview_pause_resumes_without_silence(settings):
    settings.ENABLE_FEATURE_PREVIEW = True
    settings.AUDIO_IDLE_SECONDS = 0.1
    ws = await start(mode="features")
    await until(ws, "ready")
    await ws.send_to(bytes_data=CHUNK)
    await ws.send_json_to({"type": "pause"})
    await until(ws, "features")
    assert await ws.receive_nothing(timeout=0.2)
    await ws.send_to(bytes_data=CHUNK)
    assert (await ws.receive_json_from())["samples"] == 3200
    await ws.send_json_to({"type": "pause"})
    await ws.send_json_to({"type": "stop"})
    assert (await until(ws, "done"))[-1]["status"] == "completed"
    await ws.disconnect()


async def test_preview_closes_if_client_does_not_disconnect(settings, monkeypatch):
    settings.ENABLE_FEATURE_PREVIEW = True
    monkeypatch.setattr("transcriptions.consumers.PREVIEW_CLOSE_TIMEOUT", 0.05)
    ws = await start(mode="features")
    await until(ws, "ready")
    await ws.send_json_to({"type": "stop"})
    await until(ws, "done")
    assert (await ws.receive_output())["type"] == "websocket.close"
    await ws.disconnect()


async def test_preview_access_and_limit(settings):
    settings.ENABLE_FEATURE_PREVIEW = False
    ws = await start(mode="features")
    assert (await ws.receive_output())["type"] == "websocket.send"
    assert (await ws.receive_output())["code"] == 4403
    await ws.disconnect()
    settings.ENABLE_FEATURE_PREVIEW = True
    settings.MAX_RECORDING_MS = 50
    ws = await start(mode="features")
    await until(ws, "ready")
    await ws.send_to(bytes_data=CHUNK)
    events = await until(ws, "done")
    assert [e["type"] for e in events] == ["features", "limit", "features", "done"]
    assert events[-2]["samples"] == 800
    await ws.disconnect()


async def test_anonymous_socket_rejected():
    ws = WebsocketCommunicator(TranscribeConsumer.as_asgi(), "/ws/transcribe")
    assert await ws.connect() == (False, 4401)
    await ws.disconnect()
    assert await Transcription.objects.acount() == 0


async def test_disconnect_keeps_text_and_marks_interrupted(engine):
    ws = await start()
    await until(ws, "ready")
    await ws.send_to(bytes_data=CHUNK)
    await until(ws, "final")
    await ws.disconnect(timeout=5)
    item = await Transcription.objects.aget()
    assert item.status == "interrupted"
    assert await item.segments.acount() == 2
    assert admission.active == 0


async def test_cap_is_enforced_by_server(engine, settings):
    settings.MAX_RECORDING_MS = 300
    ws = await start()
    await until(ws, "ready")
    for _ in range(6):
        await ws.send_to(bytes_data=CHUNK)
    kinds = [m["type"] for m in await until(ws, "done")]
    assert "limit" in kinds
    item = await Transcription.objects.aget()
    assert item.status == "completed" and item.duration_ms == 300


async def test_engine_error_is_reported(engine, monkeypatch):
    monkeypatch.setattr(engine, "fail", True)
    ws = await start()
    await until(ws, "ready")
    await ws.send_to(bytes_data=CHUNK)
    seen = await until(ws, "done")
    assert any("stopped unexpectedly" in m.get("message", "") for m in seen)
    assert (await Transcription.objects.aget()).status == "interrupted"


async def test_concurrency_limit(engine, settings):
    settings.MAX_CONCURRENT_RECORDINGS = 0
    ws = await start()
    assert "busy" in (await ws.receive_json_from())["message"]


async def test_start_timeout(monkeypatch):
    monkeypatch.setattr("transcriptions.consumers.START_TIMEOUT", 0.02)
    ws = await socket()
    await ws.connect()
    assert (await ws.receive_output())["code"] == 4408
    await ws.disconnect()


async def test_malformed_control_and_invalid_unicode(engine):
    ws = await socket()
    await ws.connect()
    for value in ["[" * 1500 + "]" * 1500, " " * 9000 + "{}"]:
        await ws.send_to(text_data=value)
        assert (await ws.receive_json_from())["message"] == "Malformed message"
    await ws.send_json_to({"type": "start", "title": "\ud800"})
    assert (await ws.receive_json_from())["message"] == "Malformed message"
    await ws.disconnect()


async def test_finalize_failure_never_reports_success(engine, monkeypatch):
    from unittest.mock import AsyncMock

    monkeypatch.setattr(
        "transcriptions.recognition.Recognition._finalize",
        AsyncMock(side_effect=RuntimeError("write failed")),
    )
    ws = await start()
    await until(ws, "ready")
    await ws.send_json_to({"type": "stop"})
    events = await until(ws, "done")
    assert events[-2]["type"] == "error"
    assert events[-1]["status"] == "interrupted"
    await ws.disconnect()


async def test_blank_final_keeps_pending_words(engine, monkeypatch):
    async def finish(self):
        await self.out.put(("interim", "tail"))
        await self.out.put(("final", " "))

    monkeypatch.setattr(engine, "finish", finish)
    ws = await start()
    await until(ws, "ready")
    await ws.send_json_to({"type": "stop"})
    await until(ws, "done")
    item = await Transcription.objects.aget()
    assert (await item.segments.aget()).text == "tail"
    await ws.disconnect()


async def test_pending_admission_and_malformed_controls(settings):
    settings.MAX_PENDING_SOCKETS = 1
    ws = await socket()
    assert (await ws.connect())[0]
    blocked = await socket()
    assert await blocked.connect() == (False, 4429)
    await blocked.disconnect()
    for payload in [{"type": []}, {"type": "start", "title": {}}, {"type": "pause", "x": 1}]:
        await ws.send_json_to(payload)
        assert (await ws.receive_json_from())["message"] == "Malformed message"
    assert (await ws.receive_output())["code"] == 4400
    await ws.disconnect()
    assert admission.pending == 0


async def test_preview_stop_acknowledges_exact_tail(settings):
    settings.ENABLE_FEATURE_PREVIEW = True
    ws = await start(mode="features")
    await until(ws, "ready")
    await ws.send_to(bytes_data=bytes(64002))
    assert (await ws.receive_json_from())["message"] == "Invalid audio chunk"
    await ws.send_to(bytes_data=CHUNK)
    await ws.send_to(bytes_data=b"12")
    await ws.send_json_to({"type": "stop"})
    events = await until(ws, "done")
    assert events[-1]["samples"] == events[-2]["samples"] == 1601
    assert events[-1]["peak_queue"] >= 1
    assert events[-1]["max_send_ms"] >= 0
    await ws.disconnect()


@pytest.mark.parametrize("method", ["send", "finish", "events"])
async def test_recognizer_failures_release_context(engine, method, monkeypatch):
    closed = asyncio.Event()

    @contextlib.asynccontextmanager
    async def managed(language="auto"):
        try:
            yield engine()
        finally:
            closed.set()

    async def fail(*args):
        raise RuntimeError("engine failure")

    async def failed_events(self):
        await fail()
        yield

    monkeypatch.setattr(transcriber, "open_transcriber", managed)
    monkeypatch.setattr(engine, method, failed_events if method == "events" else fail)
    ws = await start()
    await until(ws, "ready")
    if method == "send":
        await ws.send_to(bytes_data=CHUNK)
    elif method == "finish":
        await ws.send_json_to({"type": "stop"})
    assert (await until(ws, "done"))[-1]["status"] == "interrupted"
    await ws.disconnect()
    assert closed.is_set() and admission.active == 0


async def test_session_cookie_revocation(settings, monkeypatch):
    from channels.db import database_sync_to_async
    from django.test import Client

    from config.asgi import application
    from transcriptions import slots

    settings.ENABLE_FEATURE_PREVIEW = True
    settings.ALLOWED_HOSTS = ["localhost"]
    monkeypatch.setattr(slots, "RENEW_SECONDS", 0.1)
    user = await User.objects.acreate(username="user")
    client = Client()
    await database_sync_to_async(client.force_login)(user)
    cookie = client.cookies["sessionid"].value
    ws = WebsocketCommunicator(
        application,
        "/ws/transcribe",
        headers=[
            (b"origin", b"http://localhost"),
            (b"cookie", f"sessionid={cookie}".encode()),
        ],
    )
    assert (await ws.connect())[0]
    await ws.send_json_to({"type": "start", "mode": "features"})
    await until(ws, "ready")
    await database_sync_to_async(client.logout)()
    assert (await until(ws, "error"))[-1]["code"] == "session"
    assert (await ws.receive_output())["code"] == 4401
    await ws.disconnect()


async def test_expiring_shared_slots(settings):
    import uuid
    from datetime import timedelta

    from django.db.models.functions import Now

    from transcriptions import slots
    from transcriptions.models import RecordingSlot

    settings.MAX_CONCURRENT_RECORDINGS = 1
    first, second = uuid.uuid4(), uuid.uuid4()
    assert await slots.acquire(first)
    assert not await slots.acquire(second)
    assert await slots.renew(first)
    # SQLite's clock has millisecond precision. Avoid racing the next tick.
    await RecordingSlot.objects.aupdate(expires=Now() - timedelta(seconds=1))
    assert not await slots.renew(first)
    assert await slots.acquire(second)
    assert not await slots.renew(first)
    await slots.release(first)
    assert await slots.renew(second)
    await slots.release(second)
    assert not await RecordingSlot.objects.aexists()


@pytest.mark.parametrize("stage", ["create", "stream", "finalize"])
async def test_cancellation_preserves_recording_status(engine, stage, monkeypatch):
    from unittest.mock import AsyncMock

    from transcriptions.recognition import Recognition
    from transcriptions.session import AudioSession

    owner = await User.objects.acreate(username="cancel")
    session = AudioSession(AsyncMock())
    recognition = Recognition(session, AsyncMock())
    entered, resume = asyncio.Event(), asyncio.Event()
    if stage == "stream":

        async def emit(kind, **data):
            if kind == "ready":
                entered.set()

        recognition.emit = emit
    else:
        method = "_create" if stage == "create" else "_finalize"
        original = getattr(recognition, method)

        async def paused(*args):
            entered.set()
            await resume.wait()
            await original(*args)

        monkeypatch.setattr(recognition, method, paused)
        if stage == "finalize":
            await session.stop()

    task = asyncio.create_task(recognition.run("cancelled", owner))
    await asyncio.wait_for(entered.wait(), 3)
    task.cancel()
    await asyncio.sleep(0)
    resume.set()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 3)
    item = await Transcription.objects.aget(owner=owner)
    assert item.status == ("completed" if stage == "finalize" else "interrupted")


async def test_persistence_timeout_cancels_stalled_cleanup(monkeypatch):
    from transcriptions import recognition

    monkeypatch.setattr(recognition, "WRITE_TIMEOUT", 0.01)
    with pytest.raises(TimeoutError):
        await recognition._protected_write(asyncio.Event().wait())


async def test_disconnect_after_stop_while_sending(engine, monkeypatch):
    sending, resume, aborted = asyncio.Event(), asyncio.Event(), asyncio.Event()
    from transcriptions.session import AudioSession

    original_stop = AudioSession.stop

    async def observe_stop(self, *, abort=False):
        await original_stop(self, abort=abort)
        if abort:
            aborted.set()

    async def slow(self, pcm):
        sending.set()
        await resume.wait()

    monkeypatch.setattr(AudioSession, "stop", observe_stop)
    monkeypatch.setattr(engine, "send", slow)
    ws = await start()
    await until(ws, "ready")
    await ws.send_to(bytes_data=CHUNK)
    await asyncio.wait_for(sending.wait(), 2)
    await ws.send_json_to({"type": "stop"})
    closing = asyncio.create_task(ws.disconnect(timeout=5))
    await asyncio.wait_for(aborted.wait(), 2)
    resume.set()
    await closing
    item = await Transcription.objects.aget()
    assert item.status == "interrupted" and item.duration_ms == 100


async def test_cancelled_write_logs_database_failure(caplog):
    from django.db import DatabaseError

    from transcriptions.recognition import _protected_write

    entered, resume = asyncio.Event(), asyncio.Event()
    failure = DatabaseError("simulated database failure")

    async def write():
        entered.set()
        await resume.wait()
        raise failure

    task = asyncio.create_task(_protected_write(write()))
    await entered.wait()
    task.cancel("recording stopped")
    resume.set()
    with pytest.raises(asyncio.CancelledError) as cancelled:
        await task
    assert cancelled.value.__cause__ is failure
    assert any(record.exc_info and record.exc_info[1] is failure for record in caplog.records)
