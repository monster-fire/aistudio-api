"""Verify streaming compression policy and timeout semantics at the gateway boundary."""

from __future__ import annotations

import asyncio
import json
from contextlib import aclosing
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi import HTTPException
from fastapi.responses import StreamingResponse

from aistudio_api.api.schemas import GeminiGenerateContentRequest
from aistudio_api.application import api_service_gemini as gemini, retry_executor
from aistudio_api.domain.errors import TransportError
from aistudio_api.infrastructure.gateway.client import AIStudioClient, PreparedRequest
from aistudio_api.infrastructure.gateway.transport import HTTPStreamTransport


@pytest.fixture
def request_data():
    return GeminiGenerateContentRequest.model_validate(
        {"contents": [{"role": "user", "parts": [{"text": "demo"}]}]}
    )


@pytest.mark.parametrize("ipc", [False, True])
async def test_only_streams_request_identity_encoding(monkeypatch, ipc):
    transport = HTTPStreamTransport()
    seen = []

    async def respond(request):
        seen.append(request.headers.get_list("accept-encoding"))
        return httpx.Response(200, content=b"ok")

    async def ipc_stream(method, params, **kwargs):
        seen.append(httpx.Headers(params["headers"]).get_list("accept-encoding"))
        yield {"event": "done"}

    async def ipc_send(method, params, **kwargs):
        seen.append(httpx.Headers(params["headers"]).get_list("accept-encoding"))
        return {"ok": True}

    if ipc:
        process = SimpleNamespace(stream_request=ipc_stream, request=ipc_send)
        monkeypatch.setattr(transport, "_resolve_ipc_process", lambda *_: process)
    else:
        transport._client = httpx.AsyncClient(transport=httpx.MockTransport(respond))

    original = {"Accept-Encoding": "gzip", "accept-encoding": "deflate"}
    req = {
        "url": "https://example.test",
        "headers": original.copy(),
        "body": "[]",
        "cookies": {},
    }
    try:
        async for _ in transport.send_streaming_request(**req):
            pass
        await transport.send_request(**req)
        assert seen == [["identity"], ["deflate"]]
        assert req["headers"] == original
    finally:
        await transport.close()


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    "failure,expected",
    [
        (httpx.ReadTimeout("read"), 504),
        (httpx.ConnectTimeout("connect"), 504),
        (httpx.WriteTimeout("write"), 504),
        (httpx.PoolTimeout("pool"), 502),
        (httpx.ReadError("other"), 502),
    ],
)
async def test_http_transport_preserves_timeout_kind(stream, failure, expected):
    def fail(request):
        raise failure

    transport = HTTPStreamTransport()
    req = {"url": "https://example.test", "headers": {}, "body": "[]", "cookies": {}}
    async with httpx.AsyncClient(transport=httpx.MockTransport(fail)) as client:
        transport._client = client
        with pytest.raises(TransportError) as raised:
            if stream:
                async with aclosing(transport.send_streaming_request(**req)) as events:
                    async for tag, message in events:
                        if tag == "error":
                            raise TransportError(str(message))
            else:
                await transport.send_request(**req)
        assert gemini.classify_gemini_error_payload(raised.value)[0] == expected
        assert not transport._inflight


@pytest.mark.parametrize("stream", [False, True])
async def test_ipc_reports_expired_deadlines_as_timeout(monkeypatch, stream):
    async def report(*args, **kwargs):
        yield {"event": "error", "error": "context deadline exceeded"}

    process = SimpleNamespace(
        stream_request=report,
        request=AsyncMock(
            return_value={"ok": False, "error": "context deadline exceeded"}
        ),
    )
    transport = HTTPStreamTransport()
    monkeypatch.setattr(transport, "_resolve_ipc_process", lambda *_: process)
    req = {"url": "https://example.test", "headers": {}, "body": "[]", "cookies": {}}
    with pytest.raises(TransportError) as raised:
        if stream:
            async for _ in transport.send_streaming_request(**req):
                pass
        else:
            await transport.send_request(**req)
    assert gemini.classify_gemini_error_payload(raised.value)[0] == 504


@pytest.mark.parametrize("failure", [TimeoutError(), httpx.ReadTimeout("expired")])
async def test_timeout_after_output_is_recorded_as_504_without_retry(
    failure, request_data, monkeypatch
):
    async def stream(**kwargs):
        yield "body", "partial"
        raise failure

    client = MagicMock(spec=AIStudioClient)
    client.prepare_request.return_value = PreparedRequest(
        url="https://example.test", headers={}, body="[]"
    )
    client.stream_generate_content.side_effect = stream
    history = MagicMock()
    monkeypatch.setattr(gemini, "ensure_active_account", AsyncMock())
    monkeypatch.setattr(gemini.runtime_state, "record", MagicMock())
    monkeypatch.setattr(retry_executor, "record_call_history", history)
    response = await gemini.handle_gemini_generate_content(
        "demo", request_data, client, stream=True
    )
    assert isinstance(response, StreamingResponse)
    chunks = []
    async for chunk in response.body_iterator:
        assert isinstance(chunk, str) and chunk.startswith("data: ")
        chunks.append(json.loads(chunk[6:]))
    assert len(chunks) == 2
    assert chunks[-1]["error"]["code"] == 504
    assert chunks[-1]["error"]["status"] == "DEADLINE_EXCEEDED"
    assert chunks[-1]["error"]["message"]
    assert client.stream_generate_content.call_count == 1
    assert history.call_args.kwargs["http_status"] == 504


@pytest.mark.parametrize("delayed", [False, True])
async def test_generation_timeout_is_distinct_from_heartbeat(
    monkeypatch, request_data, delayed
):
    resume = asyncio.Event()

    async def fail(*args):
        if delayed:
            await resume.wait()
        raise TimeoutError("upstream expired")

    monkeypatch.setattr(gemini, "_do_generate_content", fail)
    client = MagicMock(spec=AIStudioClient)
    if not delayed:
        with pytest.raises(HTTPException) as raised:
            await gemini.handle_gemini_generate_content(
                "demo", request_data, client, stream=False
            )
        assert raised.value.status_code == 504
        return

    async def first_tick(awaitable, timeout):
        monkeypatch.setattr(gemini, "asyncio", asyncio)
        return await asyncio.wait_for(awaitable, timeout=0)

    monkeypatch.setattr(
        gemini,
        "asyncio",
        SimpleNamespace(
            create_task=asyncio.create_task,
            shield=asyncio.shield,
            wait_for=first_tick,
            CancelledError=asyncio.CancelledError,
        ),
    )
    response = await gemini.handle_gemini_generate_content(
        "demo", request_data, client, stream=False
    )
    assert isinstance(response, StreamingResponse)
    iterator = aiter(response.body_iterator)
    assert await anext(iterator) == b"\n"
    resume.set()
    chunks = [chunk async for chunk in iterator]
    assert len(chunks) == 1
    assert isinstance(chunks[0], bytes)
    assert json.loads(chunks[0])["error"] == {
        "code": 504,
        "status": "DEADLINE_EXCEEDED",
        "message": "upstream expired",
    }
