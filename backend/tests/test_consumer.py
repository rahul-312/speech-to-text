import asyncio
import contextlib

import pytest
from channels.testing import WebsocketCommunicator

# from transcriptions import polish, scripts
from transcriptions import transcriber
from transcriptions.consumers import TranscribeConsumer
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
    settings.APP_PASSCODE = "secret"
    settings.FLUSH_IDLE_SECONDS = 0.2
    TranscribeConsumer.active = 0
    holder = FakeEngine

    @contextlib.asynccontextmanager
    async def fake_open():
        yield holder()

#     async def no_polish(_pcm, _live):
#         return None

#     async def no_fix(_texts):
#         return None

    monkeypatch.setattr(transcriber, "open_transcriber", fake_open)
#     monkeypatch.setattr(polish, "polish", no_polish)
#     monkeypatch.setattr(scripts, "fix_scripts", no_fix)
    return holder


async def start(passcode="secret", **options):
    ws = WebsocketCommunicator(TranscribeConsumer.as_asgi(), "/ws/transcribe")
    assert (await ws.connect())[0]
    await ws.send_json_to({"type": "start", "passcode": passcode, "title": "T", **options})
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
    assert item.status == "completed" and item.duration_ms == 200
    segments = [(s.seq, s.text) async for s in item.segments.all()]
    assert segments == [(1, "नमस्ते world"), (2, "last words")]
    assert TranscribeConsumer.active == 0


async def test_disabled_engine_creates_no_recording(settings):
    settings.APP_PASSCODE = "secret"
    ws = await start()
    assert (await ws.receive_json_from())["code"] == "unavailable"
    assert (await ws.receive_output())["type"] == "websocket.close"
    await ws.disconnect()
    assert await Transcription.objects.acount() == 0
    assert TranscribeConsumer.active == 0


async def test_preview_isolated_streams_stop_and_disconnect(settings):
    settings.ENABLE_FEATURE_PREVIEW = True
    settings.APP_PASSCODE = "secret"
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
    assert TranscribeConsumer.active == 0


async def test_preview_pause_resumes_without_silence(settings):
    settings.APP_PASSCODE = "secret"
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
    settings.APP_PASSCODE = "secret"
    settings.ENABLE_FEATURE_PREVIEW = True
    monkeypatch.setattr("transcriptions.consumers.PREVIEW_CLOSE_TIMEOUT", 0.05)
    ws = await start(mode="features")
    await until(ws, "ready")
    await ws.send_json_to({"type": "stop"})
    await until(ws, "done")
    assert (await ws.receive_output())["type"] == "websocket.close"
    await ws.disconnect()


async def test_preview_access_and_limit(settings):
    settings.APP_PASSCODE = "secret"
    settings.ENABLE_FEATURE_PREVIEW = False
    ws = await start(mode="features")
    assert (await ws.receive_output())["type"] == "websocket.send"
    assert (await ws.receive_output())["code"] == 4403
    await ws.disconnect()
    settings.ENABLE_FEATURE_PREVIEW = True
    ws = await start("wrong", mode="features")
    assert (await ws.receive_json_from())["code"] == "passcode"
    await ws.disconnect()
    settings.MAX_RECORDING_MS = 50
    ws = await start(mode="features")
    await until(ws, "ready")
    await ws.send_to(bytes_data=CHUNK)
    events = await until(ws, "done")
    assert [e["type"] for e in events] == ["features", "limit", "features", "done"]
    assert events[-2]["samples"] == 800
    await ws.disconnect()


async def test_bad_passcode(engine):
    ws = await start("wrong")
    assert (await ws.receive_json_from())["code"] == "passcode"
    assert (await ws.receive_output())["code"] == 4401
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
    assert TranscribeConsumer.active == 0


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


# async def test_polish_replaces_live_text(engine, monkeypatch):
#     seen = {}

#     async def fake(pcm, live):
#         seen.update(size=len(pcm), live=live)
#         return [(0, 100, "नमस्ते polished world")]

#     monkeypatch.setattr(polish, "polish", fake)
#     ws = await start()
#     await until(ws, "ready")
#     await ws.send_to(bytes_data=CHUNK)
#     await until(ws, "final")
#     await ws.send_json_to({"type": "stop"})
#     kinds = [m["type"] for m in await until(ws, "done")]
#     assert "polished" in kinds
#     assert seen == {"size": 3200, "live": "नमस्ते world last words"}
#     item = await Transcription.objects.aget()
#     assert [s.text async for s in item.segments.all()] == ["नमस्ते polished world"]


# async def test_interrupted_recording_is_not_polished(engine, monkeypatch):
#     async def fail(_pcm, _live):
#         raise AssertionError("should not run")

#     monkeypatch.setattr(polish, "polish", fail)
#     ws = await start()
#     await until(ws, "ready")
#     await ws.send_to(bytes_data=CHUNK)
#     await until(ws, "final")
#     await ws.disconnect(timeout=5)
#     item = await Transcription.objects.aget()
#     assert item.status == "interrupted" and await item.segments.acount() == 2


# async def record_one(ws):
#     await until(ws, "ready")
#     await ws.send_to(bytes_data=CHUNK)
#     await until(ws, "final")
#     await ws.send_json_to({"type": "stop"})
#     await until(ws, "done")
#     item = await Transcription.objects.aget()
#     return [s.text async for s in item.segments.all()]


# async def test_scripts_are_fixed_even_without_polish(engine, monkeypatch):
#     async def fix(texts):
#         return [f"fixed {t}" for t in texts]

#     monkeypatch.setattr(scripts, "fix_scripts", fix)
#     assert await record_one(await start()) == ["fixed नमस्ते world", "fixed last words"]


# async def test_script_flip_keeps_live_text(engine, monkeypatch):
#     async def flipped(_pcm, _live):
#         return [(0, 100, "namaste world last words")]

#     monkeypatch.setattr(polish, "polish", flipped)
#     assert await record_one(await start()) == ["नमस्ते world", "last words"]
