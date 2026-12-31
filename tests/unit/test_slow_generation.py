"""Only the public generateContent HTTP response should emit keepalive bytes."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.responses import StreamingResponse

from aistudio_api.api.routes_gemini import generate_content
from aistudio_api.api.schemas import GeminiGenerateContentRequest
from aistudio_api.application import (
    api_service_gemini as gemini,
    interactions_service as interactions,
    media_operations as media,
)
from aistudio_api.domain.models import Candidate, GeneratedImage, ModelOutput
from aistudio_api.infrastructure.gateway.client import AIStudioClient, PreparedRequest
from aistudio_api.infrastructure.gateway.session import SessionContext


@pytest.fixture
def slow_client(monkeypatch):
    # Expire the first HTTP wait deterministically, without a 10-second sleep.
    async def expire_first_wait(awaitable, timeout):
        monkeypatch.setattr(gemini, "asyncio", asyncio)
        return await asyncio.wait_for(awaitable, timeout=0)

    monkeypatch.setattr(
        gemini,
        "asyncio",
        SimpleNamespace(
            create_task=asyncio.create_task,
            shield=asyncio.shield,
            CancelledError=asyncio.CancelledError,
            wait_for=expire_first_wait,
        ),
    )
    monkeypatch.setattr(
        gemini, "ensure_active_account", AsyncMock(return_value=SessionContext())
    )
    monkeypatch.setattr(gemini, "record_call_history", MagicMock())
    monkeypatch.setattr(gemini.runtime_state, "record", MagicMock())
    client = MagicMock(spec=AIStudioClient)
    client.prepare_request.return_value = PreparedRequest(
        url="https://example.test", headers={}, body="[]"
    )
    client.generate_content.return_value = ModelOutput(
        candidates=[Candidate(text="hello")]
    )
    return client


async def test_slow_interaction_returns_completed_output(monkeypatch, slow_client):
    monkeypatch.setattr(
        interactions, "interaction_store", interactions.InteractionStore()
    )
    result = await interactions.create_interaction(
        {"model": "demo", "input": "hi"}, slow_client
    )
    assert isinstance(result, dict)
    assert result["status"] == "completed"
    assert result["outputs"] == [{"type": "text", "text": "hello"}]


async def test_slow_video_fallback_returns_media(monkeypatch, slow_client):
    async def empty_video_stream(*args, **kwargs):
        yield "status", 200
        yield "chunk", b"[]"

    store = media.OperationStore()
    monkeypatch.setattr(media, "operation_store", store)
    monkeypatch.setattr(
        media, "ensure_active_account", AsyncMock(return_value=SessionContext())
    )
    monkeypatch.setattr(media, "send_upstream_interaction_stream", empty_video_stream)
    video = GeneratedImage(mime="video/mp4", data=b"video", size=5)
    slow_client.generate_content.return_value = ModelOutput(
        candidates=[Candidate(images=[video])]
    )
    result = await media.handle_gemini_predict_long_running(
        "video", {"instances": [{"prompt": "hello"}]}, slow_client
    )
    await asyncio.gather(*store._tasks)
    op = store.get(str(result["name"]))
    assert op and op.done and not op.error_message
    assert op.media_bytes == b"video"


async def test_slow_generate_content_http_keeps_newline(slow_client):
    req = GeminiGenerateContentRequest.model_validate(
        {"contents": [{"role": "user", "parts": [{"text": "hi"}]}]}
    )
    response = await generate_content("demo", req, slow_client)
    assert isinstance(response, StreamingResponse)
    chunks = [chunk async for chunk in response.body_iterator]
    assert chunks[0] == b"\n"
    payload = chunks[-1]
    assert isinstance(payload, bytes)
    assert json.loads(payload)["candidates"][0]["content"]["parts"] == [
        {"text": "hello"}
    ]
