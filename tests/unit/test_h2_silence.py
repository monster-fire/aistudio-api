"""Exercise httpcore's stream scheduler with a synthetic HTTP/2 network stream."""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock

import httpcore
import pytest
from h2.events import DataReceived, PingAckReceived
from httpcore._async.http2 import AsyncHTTP2Connection

from aistudio_api.infrastructure.gateway import h2_keepalive


def _request(timeout: float | None) -> httpcore.Request:
    return httpcore.Request(
        "GET", "https://example.test/", extensions={"timeout": {"read": timeout}}
    )


@pytest.fixture
def h2():
    h2_keepalive._install_http2_ping_keepalive()
    stream = AsyncMock(spec=httpcore.AsyncNetworkStream)
    conn = AsyncHTTP2Connection(_request(None).url.origin, stream)
    conn._events = {1: [], 3: []}
    state = MagicMock()
    state.data_to_send.return_value = b""
    conn._h2_state = state
    return conn, stream, state


@pytest.mark.parametrize("frame", ["ack", "sibling"])
async def test_other_frames_do_not_extend_stream_deadline(h2, frame):
    conn, stream, state = h2
    event = (
        MagicMock(spec=PingAckReceived)
        if frame == "ack"
        else MagicMock(spec=DataReceived, stream_id=3)
    )
    state.receive_data.return_value = [event]

    async def receive(*args):
        if stream.read.await_count > 1:
            await asyncio.sleep(0.005)
        return b"frame"

    stream.read.side_effect = receive
    with pytest.raises(httpcore.ReadTimeout):
        await asyncio.wait_for(conn._receive_stream_event(_request(0.04), 1), 1)
    assert conn.is_available()
    assert conn._read_exception is None
    if frame == "sibling":
        assert await conn._receive_stream_event(_request(1), 3) is event


async def test_short_stream_deadline_includes_waiting_for_sibling_read_lock(h2):
    conn, stream, state = h2
    reading = asyncio.Event()
    release = asyncio.Event()
    data = MagicMock(spec=DataReceived, stream_id=1)
    state.receive_data.return_value = [data]

    async def receive(*args):
        reading.set()
        await release.wait()
        return b"frame"

    stream.read.side_effect = receive
    first = asyncio.create_task(conn._receive_stream_event(_request(None), 1))
    try:
        await asyncio.wait_for(reading.wait(), 1)
        with pytest.raises(httpcore.ReadTimeout):
            await asyncio.wait_for(conn._receive_stream_event(_request(0.02), 3), 1)
    finally:
        release.set()
        assert await asyncio.wait_for(first, 1) is data
    assert conn.is_available()


async def test_ping_limit_survives_ack_and_resets_on_response_data(h2, monkeypatch):
    conn, stream, state = h2
    monkeypatch.setattr(h2_keepalive, "H2_MAX_SILENT_PINGS", 1)
    stream.read.side_effect = [httpcore.ReadTimeout(), b"ack", b"data", b"data"]
    state.receive_data.side_effect = [
        [MagicMock(spec=PingAckReceived)],
        [MagicMock(spec=DataReceived, stream_id=1)],
        [MagicMock(spec=DataReceived, stream_id=1)],
    ]
    for _ in range(2):
        await conn._receive_stream_event(_request(None), 1)
    state.ping.assert_called_once()
    interval = h2_keepalive.H2_PING_INTERVAL_SECONDS
    assert [call.args[1] for call in stream.read.await_args_list] == [
        interval,
        None,
        None,
        interval,
    ]


@pytest.mark.parametrize(("limit", "timeout"), [(0, 120), (16, 5)])
async def test_read_timeout_is_not_a_ping_tick(h2, monkeypatch, limit, timeout):
    conn, stream, state = h2
    monkeypatch.setattr(h2_keepalive, "H2_MAX_SILENT_PINGS", limit)
    stream.read.side_effect = httpcore.ReadTimeout()
    with pytest.raises(httpcore.ReadTimeout):
        await conn._receive_stream_event(_request(timeout), 1)
    assert timeout - 1 < stream.read.await_args.args[1] <= timeout
    state.ping.assert_not_called()
    assert conn.is_available()


async def test_cancelled_read_releases_lock_without_poisoning_connection(h2):
    conn, stream, state = h2
    reading = asyncio.Event()

    async def receive(*args):
        reading.set()
        await asyncio.Event().wait()

    stream.read.side_effect = receive
    task = asyncio.create_task(conn._receive_stream_event(_request(10), 1))
    await asyncio.wait_for(reading.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    stream.read.side_effect = [b"next"]
    event = MagicMock(spec=DataReceived, stream_id=3)
    state.receive_data.return_value = [event]
    assert await conn._receive_stream_event(_request(1), 3) is event
    assert conn.is_available()
