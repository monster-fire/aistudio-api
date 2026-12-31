"""Generation progress must follow real upstream work, including cancellation."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import aclosing
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest
from fastapi.responses import StreamingResponse

from aistudio_api.api.app import app
from aistudio_api.api.schemas import GeminiGenerateContentRequest
from aistudio_api.application import (
    api_service_gemini as gemini,
    request_activity,
    retry_context,
)
from aistudio_api.application.call_history import CallHistoryStore, CallRecord
from aistudio_api.config import settings
from aistudio_api.domain.errors import TransportError
from aistudio_api.domain.models import Candidate, ModelOutput
from aistudio_api.infrastructure.gateway import wire_usage_parser
from aistudio_api.infrastructure.gateway.client import AIStudioClient, PreparedRequest


@pytest.fixture
def request_data():
    return GeminiGenerateContentRequest.model_validate(
        {"contents": [{"role": "user", "parts": [{"text": "private-prompt"}]}]}
    )


@pytest.fixture
def upstream(monkeypatch):
    monkeypatch.setattr(settings, "web_password", None)
    monkeypatch.setattr(gemini, "ensure_active_account", AsyncMock())
    client = MagicMock(spec=AIStudioClient)
    client.prepare_request.return_value = PreparedRequest(
        url="https://example.test", headers={}, body="[]"
    )
    return client


@pytest.fixture
async def api():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        yield client


async def snapshot(api):
    response = await api.get("/api/call-activity")
    assert response.status_code == 200
    assert "private-prompt" not in response.text
    return response.json()


async def test_thinking_body_and_completion_are_distinct(upstream, request_data, api):
    async def stream(**kwargs):
        yield "thinking", "private-prompt"
        yield "body", "response"
        yield "usage", {"completion_tokens": 13}
        yield "finish_reason", 1

    upstream.stream_generate_content.side_effect = stream
    result = await gemini.handle_gemini_generate_content(
        "demo", request_data, upstream, stream=True
    )
    assert isinstance(result, StreamingResponse)
    assert isinstance(result.body_iterator, AsyncGenerator)
    async with aclosing(result.body_iterator) as body:
        await anext(body)
        data = await snapshot(api)
        row = data["items"][0]
        assert data["active"] == 1
        assert row["phase"] == "thinking"
        assert row["first_token_kind"] == "thinking"
        assert row["first_body_ms"] is None
        await anext(body)
        row = (await snapshot(api))["items"][0]
        assert row["phase"] == "generating"
        assert row["upstream_ms"] <= row["first_token_ms"] <= row["first_body_ms"]
        async for _ in body:
            pass
    data = await snapshot(api)
    done = data["items"][0]
    assert data["active"] == 0
    assert done["id"] == row["id"] and done["status"] == "success"
    assert done["output_tokens"] == 13 and done["tokens_per_second"] > 0
    assert done["attempts"] == 1


async def test_activity_cleanup_on_stream_close(upstream, request_data, api):
    async def stream(**kwargs):
        yield "body", "partial"

    upstream.stream_generate_content.side_effect = stream
    resp = await gemini.handle_gemini_generate_content(
        "demo", request_data, upstream, stream=True
    )
    assert isinstance(resp, StreamingResponse)
    assert isinstance(resp.body_iterator, AsyncGenerator)
    await anext(resp.body_iterator)
    await resp.body_iterator.aclose()
    data = await snapshot(api)
    assert data["active"] == 0
    assert data["items"][0]["status"] == "aborted"


async def test_waiting_generation_survives_history_clear(upstream, request_data, api):
    ready, resume = asyncio.Event(), asyncio.Event()

    async def generate(**kwargs):
        ready.set()
        await resume.wait()
        return ModelOutput(candidates=[Candidate(text="ok")])

    upstream.generate_content.side_effect = generate
    task = asyncio.create_task(
        gemini.generate_content_result("demo", request_data, upstream)
    )
    try:
        await asyncio.wait_for(ready.wait(), 1)
        await api.delete("/api/call-records")
        data = await snapshot(api)
        assert data["active"] == 1 and len(data["items"]) == 1
        assert data["items"][0]["phase"] == "waiting"
    finally:
        resume.set()
        await task
    done = (await snapshot(api))["items"][0]
    assert done["first_token_kind"] == "complete" and done["status"] == "success"
    await api.delete("/api/call-records")
    assert not (await snapshot(api))["items"]


async def test_activity_requires_web_auth(monkeypatch, api):
    monkeypatch.setattr(settings, "web_password", "test-admin")
    assert (await api.get("/api/call-activity")).status_code == 401


@pytest.fixture
def history(monkeypatch):
    monkeypatch.setattr(settings, "persist_stats", False)
    store = CallHistoryStore()
    monkeypatch.setattr(retry_context, "call_history_store", store)
    monkeypatch.setattr(gemini.runtime_state, "record", MagicMock())
    return store


def test_speed_requires_distinct_advancing_samples(monkeypatch):
    now = MagicMock(return_value=0.0)
    monkeypatch.setattr(request_activity, "time", MagicMock(monotonic=now))
    row = request_activity.GenerationActivity("demo", True, started=0.0)
    try:
        row.preparing()
        row.sent()
        now.return_value = 10
        row.sample_usage(100)
        now.return_value = 10.01
        row.sample_usage(110)
        assert row.snapshot()["generation_tokens_per_second"] is None
        now.return_value = 12
        row.sample_usage(140)
        now.return_value = 16
        row.sample_usage(140)
        assert row.snapshot()["generation_tokens_per_second"] == 20
        row.preparing()
        assert row.snapshot()["generation_tokens_per_second"] is None
    finally:
        row.finish("aborted")


async def test_history_and_activity_share_attempts_without_raw_errors(
    upstream, api, monkeypatch, history
):
    req = GeminiGenerateContentRequest.model_validate(
        {
            "contents": [
                {"parts": [{"inlineData": {"mimeType": "image/png", "data": "YQ=="}}]}
            ]
        }
    )
    upstream.generate_content.side_effect = [
        TransportError("private-prompt"),
        ModelOutput(
            candidates=[
                Candidate(
                    function_calls=[{"name": "demo", "args": {}}], finish_reason=2
                )
            ],
            usage={"prompt_tokens": 8, "completion_tokens": 4, "tool_tokens": 3},
        ),
    ]
    monkeypatch.setattr(
        gemini, "handle_attempt_exception", AsyncMock(return_value=True)
    )
    result = await gemini.generate_content_result("demo", req, upstream)
    row = (await snapshot(api))["items"][0]
    assert result.candidates[0].finishReason == row["finish_reason"] == "MAX_TOKENS"
    assert row["id"] == row["request_id"]
    query = history.query(search=row["request_id"])
    assert query["total"] == 1
    saved = query["items"][0]
    assert saved["request_id"] == row["request_id"]
    for item in (row, saved):
        assert (
            item["has_image"] and item["tool_count"] == 1 and item["tool_tokens"] == 3
        )
        assert item["generation_tokens_per_second"] is None
        details = item["attempt_details"]
        assert [detail["attempt"] for detail in details] == [1, 2]
        assert "502" in details[0]["reason"] and details[1]["reason"] is None
        assert all(detail["duration_ms"] >= 0 for detail in details)
        assert "private-prompt" not in str(item)
    assert CallRecord.from_dict(saved).to_dict() == saved
    old = CallRecord.from_dict({"id": "old"})
    assert old.request_id == "old" and not old.attempt_details


async def test_stream_metrics_do_not_leak_across_consumers(
    upstream, request_data, api, history, monkeypatch
):
    now = MagicMock(return_value=0.0)
    monkeypatch.setattr(request_activity, "time", MagicMock(monotonic=now))

    async def stream(**kwargs):
        on_count = wire_usage_parser.usage_observer.get()
        on_sources = wire_usage_parser.source_observer.get()
        assert on_count and on_sources
        now.return_value = 20
        on_count(10)
        on_sources(3)
        yield "thinking", "thinking"
        now.return_value = 22
        on_count(70)
        yield "tool_calls", [{"name": "one", "args": {}}, {"name": "two", "args": {}}]
        yield "usage", {"completion_tokens": 70, "tool_tokens": 5}
        yield "finish_reason", 1

    upstream.stream_generate_content.side_effect = stream
    resp = await gemini.handle_gemini_generate_content(
        "demo", request_data, upstream, stream=True
    )
    assert isinstance(resp, StreamingResponse)
    iterator = aiter(resp.body_iterator)
    await asyncio.wait_for(anext(iterator), 2)
    assert wire_usage_parser.usage_observer.get() is None
    async for _ in iterator:
        assert wire_usage_parser.source_observer.get() is None
    row = (await snapshot(api))["items"][0]
    saved = history.query(search=row["id"])["items"][0]
    for item in (row, saved):
        assert item["source_count"] == 3 and item["tool_count"] == 2
        assert item["generation_tokens_per_second"] == 30
        assert item["tool_tokens"] == 5 and item["finish_reason"] == "STOP"
    assert not request_activity.current_activity.get()
