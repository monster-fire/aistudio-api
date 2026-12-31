"""Generation must honor RPC statuses even when the HTTP envelope is successful."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import StreamingResponse

from aistudio_api.api.schemas import GeminiGenerateContentRequest
from aistudio_api.application import api_service_gemini as gemini, retry_executor
from aistudio_api.domain.errors import RequestError, TransportError, UsageLimitExceeded
from aistudio_api.infrastructure.gateway.client import AIStudioClient, PreparedRequest
from aistudio_api.infrastructure.gateway.stream_parser import (
    IncrementalJSONStreamParser,
)

_PREPARED = PreparedRequest(url="https://example.test", headers={}, body="[]")


def _chunk(text: str, *parts: list[object]) -> list[object]:
    return [[[[[[None, text], *parts], "model"], 1]]]


def _client(monkeypatch, raw: str, *, status: int = 200) -> AIStudioClient:
    client = AIStudioClient()
    data = raw.encode()

    async def send_stream(**kwargs):
        yield "status", status
        for i in range(len(data)):
            yield "chunk", data[i : i + 1]

    monkeypatch.setattr(client.session, "send_streaming_request", send_stream)
    monkeypatch.setattr(
        client.session, "send_request", AsyncMock(return_value=(status, data))
    )
    return client


async def _generate(client: AIStudioClient, stream: bool) -> None:
    if stream:
        async for _ in client.stream_generate_content(prepared=_PREPARED):
            pass
    else:
        await client.generate_content(prepared=_PREPARED)


@pytest.mark.parametrize("stream", [False, True])
@pytest.mark.parametrize(
    ("raw", "http_status", "message"),
    [
        ('[4,"deadline exceeded"]', 504, "deadline exceeded"),
        ('[null, [3, "bad argument"]]', 400, "bad argument"),
        (')]}\'\n[,[14,"过载",,,]]', 503, "过载"),
        (json.dumps([[_chunk("partial")], [13, "broken"]]), 500, "broken"),
        (json.dumps([[_chunk("a")], [_chunk("b")], [14, "busy"]]), 503, "busy"),
    ],
)
async def test_embedded_rpc_status(monkeypatch, stream, raw, http_status, message):
    with pytest.raises(RequestError, match=message) as raised:
        await _generate(_client(monkeypatch, raw), stream)
    assert raised.value.status == http_status


@pytest.mark.parametrize("stream", [False, True])
async def test_embedded_quota_preserves_details(monkeypatch, stream):
    details = [["type.googleapis.com/google.rpc.RetryInfo", [120, 0]]]
    raw = json.dumps([None, [8, "quota exceeded", details]])
    with pytest.raises(UsageLimitExceeded) as raised:
        await _generate(_client(monkeypatch, raw), stream)
    assert raised.value.quota_info is not None
    assert raised.value.quota_info.retry_after_seconds == 120


@pytest.mark.parametrize("stream", [False, True])
async def test_http_error_still_uses_normal_classification(monkeypatch, stream):
    client = _client(monkeypatch, '[4, "deadline exceeded"]', status=429)
    with pytest.raises(UsageLimitExceeded):
        await _generate(client, stream)


@pytest.mark.parametrize("stream", [False, True])
async def test_nested_json_object_is_not_an_error_envelope(monkeypatch, stream):
    client = _client(monkeypatch, '{"sample": [null, [4, "deadline exceeded"]]}')
    with pytest.raises(TransportError):
        await _generate(client, stream)


@pytest.mark.parametrize("stream", [False, True])
async def test_usage_frame_is_not_a_status(monkeypatch, stream):
    chunk = _chunk("valid")
    chunk.extend([None, [5, "10", 15]])
    await _generate(_client(monkeypatch, json.dumps([[chunk]])), stream)


async def test_nested_status_shapes_are_not_rpc_errors(monkeypatch):
    text = 'example: [null,[8,"quota exceeded"]]'
    arg = {"sample": [14, "busy"], "error": {"code": 8, "message": "quota"}}
    chunk = _chunk(text, [None, None, None, ["demo", arg]])
    raw = json.dumps([[chunk, [None, [1, [], "Blocked"]]]])
    client = _client(monkeypatch, raw)
    output = await client.generate_content(prepared=_PREPARED)
    assert output.text == text
    assert output.candidates[0].function_calls
    events = dict(
        [event async for event in client.stream_generate_content(prepared=_PREPARED)]
    )
    assert events["body"] == text
    assert events["tool_calls"]
    assert events["finish_reason"] == 3


@pytest.mark.parametrize(
    "suffix", ['[0, "ok"]', '[false, "no"]', '[17, "unknown"]', '[4, ""]']
)
def test_only_defined_nonzero_rpc_codes_and_messages_are_recognized(suffix):
    chunk = _chunk("valid")
    raw = "[[" + json.dumps(chunk) + "], " + suffix + "]"
    assert list(IncrementalJSONStreamParser().feed(raw)) == [chunk]


def test_incomplete_or_oversized_status_cannot_become_success():
    parser = IncrementalJSONStreamParser()
    assert not list(parser.feed('[[], [4, "partial'))
    with pytest.raises(TransportError):
        list(parser.finish())
    with pytest.raises(TransportError):
        list(IncrementalJSONStreamParser().feed('[[], [4,"' + "x" * 70000))


def test_status_after_many_chunks_is_incremental_and_bounded():
    parser = IncrementalJSONStreamParser()
    chunk = _chunk("body" * 100)
    assert not list(parser.feed("[["))
    for _ in range(500):
        assert list(parser.feed(json.dumps(chunk) + ",")) == [chunk]
        assert len(parser.buffer) < 65536
    with pytest.raises(RequestError, match="busy"):
        list(parser.feed('[]], [14, "busy"]]'))


async def test_late_error_neither_retries_nor_finishes_successfully(monkeypatch):
    client = AIStudioClient()
    attempts = 0

    async def send_stream(**kwargs):
        nonlocal attempts
        attempts += 1
        yield "status", 200
        yield "chunk", ("[[" + json.dumps(_chunk("partial"))).encode()
        yield "chunk", b'], [14, "busy"]]'

    monkeypatch.setattr(client.session, "send_streaming_request", send_stream)
    monkeypatch.setattr(client, "prepare_request", AsyncMock(return_value=_PREPARED))
    monkeypatch.setattr(gemini, "ensure_active_account", AsyncMock())
    monkeypatch.setattr(gemini.runtime_state, "record", MagicMock())
    monkeypatch.setattr(retry_executor, "record_call_history", MagicMock())
    request = GeminiGenerateContentRequest.model_validate(
        {"contents": [{"role": "user", "parts": [{"text": "demo"}]}]}
    )
    response = await gemini.handle_gemini_generate_content(
        "demo", request, client, stream=True
    )
    assert isinstance(response, StreamingResponse)
    events = []
    async for item in response.body_iterator:
        assert isinstance(item, str) and item.startswith("data: ")
        events.append(json.loads(item[6:]))
    assert len(events) == 2
    assert events[0]["candidates"][0]["content"]["parts"][0]["text"] == "partial"
    assert events[1]["error"]["code"] == 503
    assert attempts == 1
