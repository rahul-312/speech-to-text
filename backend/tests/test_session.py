"""Exercise buffering independently of Channels, the database and a recognizer."""

from unittest.mock import AsyncMock, call

import pytest
from speech_engine.config import BYTES_PER_MS

from transcriptions.session import MAX_CHUNK_BYTES, AudioSession


@pytest.mark.parametrize(
    "invalid", [b"", b"x", bytes(MAX_CHUNK_BYTES + 2)], ids=["empty", "odd", "large"]
)
async def test_bad_chunks_do_not_reach_the_sink(invalid):
    emit, sink = AsyncMock(), AsyncMock()
    session = AudioSession(emit)
    await session.push(invalid)
    await session.stop()
    assert await session.pump(sink)
    emit.assert_awaited_once_with("error", message="Invalid audio chunk")
    sink.send.assert_not_awaited()
    sink.finish.assert_awaited_once()


async def test_overflow_can_abort_without_waiting_for_a_reader(settings):
    settings.AUDIO_QUEUE_SIZE = 1
    emit, sink = AsyncMock(), AsyncMock()
    session = AudioSession(emit)
    await session.push(b"12")
    await session.push(b"34")
    assert session.stopping
    assert not await session.pump(sink)
    sink.send.assert_awaited_once_with(b"12")
    emit.assert_awaited_once_with("error", message="Audio processing fell too far behind")
    sink.finish.assert_awaited_once()


async def test_stop_drains_accepted_audio_only_once():
    sink = AsyncMock()
    session = AudioSession(AsyncMock())
    await session.push(b"12")
    await session.pause()
    await session.push(bytes(BYTES_PER_MS - 2))
    await session.stop()
    await session.stop()
    await session.push(b"34")
    assert await session.pump(sink)
    assert sink.send.await_args_list == [call(b"12"), call(bytes(BYTES_PER_MS - 2))]
    assert session.audio_ms == 1
    sink.finish.assert_awaited_once()


async def test_idle_session_is_interrupted(settings):
    settings.AUDIO_IDLE_SECONDS = 0.01
    emit, sink = AsyncMock(), AsyncMock()
    session = AudioSession(emit)
    assert not await session.pump(sink)
    emit.assert_awaited_once_with("error", message="No audio received")
    sink.finish.assert_awaited_once()


async def test_pause_does_not_bypass_wall_clock_limit(settings):
    settings.MAX_RECORDING_MS = 20
    emit, sink = AsyncMock(), AsyncMock()
    session = AudioSession(emit)
    await session.pause()
    assert await session.pump(sink)
    emit.assert_awaited_once_with("limit")
    sink.finish.assert_awaited_once()


async def test_stalled_send_is_cancelled(settings):
    import asyncio

    settings.AUDIO_IO_TIMEOUT = 0.01
    session = AudioSession(AsyncMock())
    sink = AsyncMock()
    cancelled = asyncio.Event()

    async def stall(data):
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()

    sink.send.side_effect = stall
    await session.push(b"12")
    with pytest.raises(TimeoutError):
        await session.pump(sink)
    assert cancelled.is_set()


async def test_backlog_coalesces_only_intermediate_updates():
    from transcriptions.feature_preview import FeaturePreview

    emit = AsyncMock()
    session = AudioSession(emit)
    for _ in range(20):
        await session.push(bytes(3200))
    await session.stop()
    preview = FeaturePreview(emit, session)
    assert await session.pump(preview)
    assert emit.await_count < 21
    assert emit.await_args.kwargs["samples"] == 32000
    assert emit.await_args.kwargs["frames"] == 199
    assert emit.await_args.kwargs["queue_depth"] == 0


@pytest.mark.parametrize("stage", ["send", "finish"])
async def test_abort_overrides_stop_during_drain(stage):
    import asyncio

    entered, resume = asyncio.Event(), asyncio.Event()

    async def slow(*args):
        entered.set()
        await resume.wait()

    sink = AsyncMock()
    getattr(sink, stage).side_effect = slow
    session = AudioSession(AsyncMock())
    await session.push(b"12")
    await session.stop()
    pump = asyncio.create_task(session.pump(sink))
    await asyncio.wait_for(entered.wait(), 1)
    await session.stop(abort=True)
    resume.set()
    assert not await pump
    sink.send.assert_awaited_once_with(b"12")
    sink.finish.assert_awaited_once()
