"""Exercise reconnects through the complete ASGI stack without a real upstream."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from aistudio_api.api.app import app
from aistudio_api.api.dependencies import get_client
from aistudio_api.api.replay import replay_store
from aistudio_api.application import api_service_gemini as gemini
from aistudio_api.application.cached_contents import cached_content_store
from aistudio_api.config import settings
from aistudio_api.domain.errors import RequestError
from aistudio_api.domain.models import Candidate, ModelOutput
from aistudio_api.infrastructure.gateway.client import AIStudioClient, PreparedRequest

STREAM = "/v1beta/models/demo:streamGenerateContent"
GENERATE = "/v1/models/demo:generateContent"
BODY = {"contents": [{"role": "user", "parts": [{"text": "hello"}]}]}
HEADERS = {"x-goog-api-key": "a"}
ADMIN = {"x-goog-api-key": "admin"}


@pytest.fixture
def upstream(monkeypatch):
    client = MagicMock(spec=AIStudioClient)
    client.started = asyncio.Event()
    client.release = asyncio.Event()
    client.closed = asyncio.Event()
    client.fail = False
    client.prepare_request.return_value = PreparedRequest(
        url="https://example.test", headers={}, body="[]"
    )

    async def stream(**kwargs):
        try:
            yield "body", f"prefix-{client.stream_generate_content.call_count}"
            await client.release.wait()
            if client.fail:
                raise RequestError(400, "synthetic failure")
            yield "body", "tail"
            yield "finish_reason", 1
        finally:
            client.closed.set()

    async def generate(**kwargs):
        number = client.generate_content.await_count
        client.started.set()
        await client.release.wait()
        return ModelOutput(candidates=[Candidate(text=f"answer-{number}")])

    client.stream_generate_content.side_effect = stream
    client.generate_content.side_effect = generate
    monkeypatch.setattr(gemini, "ensure_active_account", AsyncMock())
    monkeypatch.setattr(gemini.runtime_state, "record", MagicMock())
    monkeypatch.setattr(settings, "persist_stats", False)
    monkeypatch.setattr(settings, "api_keys", frozenset({"a", "b"}))
    monkeypatch.setattr(settings, "web_password", "admin")
    monkeypatch.setattr(settings, "cache_replay", True)
    monkeypatch.setitem(app.dependency_overrides, get_client, lambda: client)
    return client


@pytest.fixture
async def api(upstream):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test", headers=HEADERS
    ) as http:
        try:
            yield http
        finally:
            upstream.release.set()
            await replay_store.close()


async def disconnect(path, *, started=None, headers=HEADERS, body=BODY):
    """Disconnect on the first SSE body or while waiting for a JSON response."""
    request = httpx.Request("POST", f"http://test{path}", json=body, headers=headers)
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "POST",
        "path": path,
        "scheme": "http",
        "headers": [(name.lower(), value) for name, value in request.headers.raw],
        "query_string": b"",
    }
    sent = False
    first_body = asyncio.Event()

    async def receive():
        nonlocal sent
        if not sent:
            sent = True
            return {"type": "http.request", "body": request.content}
        await (started or first_body).wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body" and message.get("body"):
            first_body.set()

    await asyncio.wait_for(app(scope, receive, send), 2)
    assert first_body.is_set() is (started is None)


async def activity(api):
    result = await api.get("/api/call-activity", headers=ADMIN)
    assert result.status_code == 200
    return result.json()


async def test_stream_replays_prefix_then_joins_live_output_once(api, upstream):
    await disconnect(STREAM)
    before = await activity(api)
    assert before["active"] == 1 and before["items"][0]["detached"]
    assert before["items"][0]["delivery_status"] == "receiving"
    assert (
        0 < before["items"][0]["expires_in_seconds"] <= before["replay"]["ttl_seconds"]
    )
    assert before["replay"]["detached"] == 1 and before["replay"]["bytes"] > 0
    retry = asyncio.create_task(api.post(STREAM, json=BODY))
    try:
        async with asyncio.timeout(2):
            while (await activity(api))["items"][0]["detached"]:
                await asyncio.sleep(0)
        assert (await activity(api))["items"][0]["delivery_status"] == "replaying"
    finally:
        upstream.release.set()
        response = await asyncio.wait_for(retry, 2)
    assert response.headers["x-aistudio-replay"] == "hit"
    chunks = [
        json.loads(line[6:])
        for line in response.text.splitlines()
        if line.startswith("data: ")
    ]
    candidates = [chunk["candidates"][0] for chunk in chunks]
    assert [p["text"] for c in candidates for p in c["content"]["parts"]] == [
        "prefix-1",
        "tail",
    ]
    assert candidates[-1]["finishReason"] == "STOP"
    assert upstream.stream_generate_content.call_count == 1
    done = (await activity(api))["items"][0]
    assert done["id"] == before["items"][0]["id"]
    assert done["delivery_status"] == "replayed" and done["replay_count"] == 1
    assert done["expires_in_seconds"] is None
    fresh = await api.post(STREAM, json=BODY)
    assert "prefix-2" in fresh.text and fresh.headers.get("x-aistudio-replay") != "hit"


async def test_finished_json_replay_is_scoped_and_consumed(api, upstream):
    headers = {**HEADERS, "Idempotency-Key": "first"}
    await disconnect(GENERATE, started=upstream.started, headers=headers)
    assert (await activity(api))["items"][0]["detached"]
    upstream.release.set()
    async with asyncio.timeout(2):
        while (await activity(api))["active"]:
            await asyncio.sleep(0)
    waiting = await activity(api)
    assert waiting["replay"]["pending"] == 1 and waiting["replay"]["detached"] == 0
    assert waiting["items"][0]["delivery_status"] == "pending"
    other_body = {"contents": [{"role": "user", "parts": [{"text": "changed"}]}]}
    misses = [
        (GENERATE, BODY, {"x-goog-api-key": "b"}),
        (GENERATE, BODY, {"Idempotency-Key": "other"}),
        (GENERATE, other_body, {}),
        ("/v1beta/models/demo:generateContent", BODY, {}),
    ]
    for path, body, other in misses:
        miss = await api.post(path, json=body, headers=headers | other)
        assert (
            miss.status_code == 200 and miss.headers.get("x-aistudio-replay") != "hit"
        )
    hit = await api.post(GENERATE, json=BODY, headers=headers)
    assert hit.headers["x-aistudio-replay"] == "hit"
    assert hit.json()["candidates"][0]["content"]["parts"][0]["text"] == "answer-1"
    assert upstream.generate_content.await_count == 1 + len(misses)
    await api.post(GENERATE, json=BODY, headers=headers)
    assert upstream.generate_content.await_count == 2 + len(misses)


async def test_attached_requests_are_independent(api, upstream):
    calls = [asyncio.create_task(api.post(GENERATE, json=BODY)) for _ in range(2)]
    try:
        async with asyncio.timeout(2):
            while upstream.generate_content.await_count != 2:
                await asyncio.sleep(0)
    finally:
        upstream.release.set()
        responses = await asyncio.wait_for(asyncio.gather(*calls), 2)
    assert all(r.status_code == 200 for r in responses)
    items = (await activity(api))["items"][:2]
    assert all(item["delivery_status"] == "delivered" for item in items)
    assert sum(bool(item["delivery_reason"]) for item in items) == 1


async def test_detached_stream_error_is_not_replayed(api, upstream):
    upstream.fail = True
    await disconnect(STREAM)
    upstream.release.set()
    async with asyncio.timeout(2):
        while (await activity(api))["active"]:
            await asyncio.sleep(0)
    assert (await activity(api))["items"][0]["status"] == "error"
    assert (await activity(api))["items"][0]["delivery_status"] == "failed"
    upstream.fail = False
    fresh = await api.post(STREAM, json=BODY)
    assert "prefix-2" in fresh.text and fresh.headers.get("x-aistudio-replay") != "hit"


async def test_disabled_replay_closes_disconnected_stream(api, upstream, monkeypatch):
    monkeypatch.setattr(settings, "cache_replay", False)
    await disconnect(STREAM)
    await asyncio.wait_for(upstream.closed.wait(), 2)
    data = await activity(api)
    assert data["active"] == 0 and data["items"][0]["delivery_status"] == "cancelled"


@pytest.mark.parametrize("path", [STREAM, GENERATE])
async def test_delivery_without_replay_uses_normal_http_path(
    api, upstream, monkeypatch, path
):
    monkeypatch.setattr(settings, "cache_replay", False)
    upstream.release.set()
    response = await api.post(path, json=BODY)
    assert response.status_code == 200
    assert "x-aistudio-replay" not in response.headers and not replay_store._entries
    item = (await activity(api))["items"][0]
    assert item["status"] == "success" and item["delivery_status"] == "delivered"


async def test_replay_bypass_keeps_normal_response(api, upstream, monkeypatch):
    upstream.release.set()
    resp = await api.post(GENERATE, json=BODY, headers={"X-Aistudio-Replay": "off"})
    assert resp.status_code == 200 and "x-aistudio-replay" not in resp.headers
    monkeypatch.setattr(settings, "api_keys", frozenset())
    monkeypatch.setattr("aistudio_api.api.replay.get_configured_api_keys", frozenset)
    resp = await api.post(GENERATE, json=BODY)
    assert resp.status_code == 200 and "x-aistudio-replay" not in resp.headers
    assert not replay_store._entries


@pytest.mark.parametrize("limit", ["entry_bytes", "total_bytes", "max_entries"])
async def test_replay_limits_do_not_truncate_connected_output(
    api, upstream, monkeypatch, limit
):
    monkeypatch.setattr(replay_store, limit, 0)
    upstream.release.set()
    resp = await api.post(STREAM, json=BODY)
    assert resp.status_code == 200
    assert "prefix-1" in resp.text and "tail" in resp.text and "STOP" in resp.text
    assert not replay_store._entries
    item = (await activity(api))["items"][0]
    assert item["delivery_status"] == "delivered" and item["delivery_reason"]


async def test_expiry_cancels_disconnected_producer(api, upstream, monkeypatch):
    monkeypatch.setattr(replay_store, "ttl", 0.01)
    await disconnect(STREAM)
    await asyncio.wait_for(upstream.closed.wait(), 2)
    async with asyncio.timeout(2):
        while (await activity(api))["active"]:
            await asyncio.sleep(0)
    assert (await activity(api))["items"][0]["status"] == "aborted"
    assert (await activity(api))["items"][0]["delivery_status"] == "expired"
    assert not replay_store._entries


async def test_cancel_only_stops_detached_requests(api, upstream):
    admin = {"x-goog-api-key": "admin"}
    task = asyncio.create_task(api.post(GENERATE, json=BODY))
    try:
        await asyncio.wait_for(upstream.started.wait(), 2)
        item = (await activity(api))["items"][0]
        url = f"/api/call-activity/{item['id']}"
        assert (await api.delete(url, headers=admin)).json() == {"cancelled": False}
    finally:
        upstream.release.set()
        await asyncio.wait_for(task, 2)
    upstream.release.clear()
    await disconnect(STREAM)
    item = (await activity(api))["items"][0]
    url = f"/api/call-activity/{item['id']}"
    assert (await api.delete(url)).status_code == 401
    assert (await api.delete(url, headers=admin)).json() == {"cancelled": True}
    assert upstream.closed.is_set() and not replay_store._entries
    assert (await activity(api))["items"][0]["status"] == "aborted"
    assert (await activity(api))["items"][0]["delivery_status"] == "cancelled"


async def test_failure_before_headers_retains_gemini_error(api, upstream):
    upstream.generate_content.side_effect = RequestError(400, "bad request")
    resp = await api.post(GENERATE, json=BODY)
    assert resp.status_code == 400
    assert resp.json()["error"]["status"] == "INVALID_ARGUMENT"
    assert not replay_store._entries
    assert (await activity(api))["items"][0]["delivery_status"] == "failed"


@pytest.mark.parametrize("clear_first", [False, True])
async def test_shutdown_wakes_waiting_reader(api, upstream, clear_first):
    task = asyncio.create_task(api.post(GENERATE, json=BODY))
    await asyncio.wait_for(upstream.started.wait(), 2)
    if clear_first:
        await api.delete("/api/replay", headers=ADMIN)
    await asyncio.wait_for(replay_store.close(), 2)
    resp = await asyncio.wait_for(task, 2)
    assert resp.status_code == 503
    assert not replay_store._entries and (await activity(api))["active"] == 0
    assert not replay_store._producers


async def test_shutdown_after_sse_start_finishes_with_gemini_error(api, upstream):
    task = asyncio.create_task(api.post(STREAM, json=BODY))
    async with asyncio.timeout(2):
        while True:
            data = await activity(api)
            if data["active"] and data["items"][0]["first_body_ms"] is not None:
                break
            await asyncio.sleep(0)
        await replay_store.close()
        response = await task
    assert response.status_code == 200
    assert (
        json.loads(response.text.strip().splitlines()[-1][6:])["error"]["code"] == 503
    )
    assert not replay_store._entries and (await activity(api))["active"] == 0


async def test_replay_distinguishes_explicit_cached_content_from_inline(api, upstream):
    prefix = {"role": "user", "parts": [{"text": "context"}]}
    entry = cached_content_store.create(model="demo", contents=[prefix], token_count=4)
    cached = {**BODY, "cachedContent": entry.name}
    inline = {"contents": [prefix, *BODY["contents"]]}
    try:
        await disconnect(GENERATE, started=upstream.started, body=cached)
        upstream.release.set()
        other = await api.post(GENERATE, json=inline)
        assert other.headers["x-aistudio-replay"] == "miss"
        retry = await api.post(GENERATE, json=cached)
        assert retry.headers["x-aistudio-replay"] == "hit"
        assert upstream.generate_content.await_count == 2
    finally:
        cached_content_store.delete(entry.name)


async def test_replay_controls_require_admin_and_validate_updates(api, monkeypatch):
    assert (await api.patch("/api/replay", json={"enabled": False})).status_code == 401
    assert (await api.delete("/api/replay")).status_code == 401
    for invalid in ({"max_detached": 0}, {"max_detached": 17}, {"enabled": "no"}):
        resp = await api.patch("/api/replay", headers=ADMIN, json=invalid)
        assert resp.status_code == 400
    replay = (await activity(api))["replay"]
    assert replay["enabled"] and replay["available"] and replay["keep_receiving"]
    assert replay["max_detached"] == 4
    assert replay["entries"] == replay["bytes"] == 0
    monkeypatch.setattr(settings, "api_keys", frozenset())
    monkeypatch.setattr("aistudio_api.api.replay.get_configured_api_keys", frozenset)
    assert not (await activity(api))["replay"]["available"]


async def test_detached_limit_only_gates_new_background_work(
    api, upstream, monkeypatch
):
    monkeypatch.setattr(replay_store, "max_detached", 4)
    for key in ("one", "two"):
        await disconnect(STREAM, headers={**HEADERS, "Idempotency-Key": key})
    patch = await api.patch("/api/replay", headers=ADMIN, json={"max_detached": 1})
    assert patch.json()["detached"] == 2
    await disconnect(STREAM, headers={**HEADERS, "Idempotency-Key": "three"})
    data = await activity(api)
    assert data["active"] == data["replay"]["detached"] == 2
    assert data["items"][2]["delivery_status"] == "cancelled"
    assert data["items"][2]["delivery_reason"]
    upstream.release.set()
    async with asyncio.timeout(2):
        while (await activity(api))["active"]:
            await asyncio.sleep(0)
    assert (await activity(api))["replay"]["pending"] == 2


async def test_no_background_generation_before_upstream_starts(api, upstream):
    async def prepare(**kwargs):
        upstream.started.set()
        await upstream.release.wait()

    upstream.prepare_request.side_effect = prepare
    await disconnect(GENERATE, started=upstream.started)
    data = await activity(api)
    assert data["active"] == data["replay"]["entries"] == 0
    assert data["items"][0]["delivery_status"] == "cancelled"
    upstream.generate_content.assert_not_awaited()


@pytest.mark.parametrize("action", ["clear", "disable", "stop_receiving"])
async def test_replay_controls_preserve_attached_output(
    api, upstream, monkeypatch, action
):
    monkeypatch.setattr(replay_store, "keep_receiving", True)
    await disconnect(STREAM)
    live = asyncio.create_task(api.post(GENERATE, json=BODY))
    try:
        await asyncio.wait_for(upstream.started.wait(), 2)
        if action == "clear":
            cleared = await api.delete("/api/replay", headers=ADMIN)
            assert cleared.json() == {"cleared": 2}
        else:
            key = "enabled" if action == "disable" else "keep_receiving"
            patch = await api.patch("/api/replay", headers=ADMIN, json={key: False})
            assert patch.json()[key] is False
        data = await activity(api)
        assert upstream.closed.is_set() and data["active"] == 1
        assert data["replay"]["detached"] == 0
        assert data["replay"]["entries"] == (1 if action == "stop_receiving" else 0)
        assert data["items"][1]["delivery_status"] == (
            "cancelled" if action == "stop_receiving" else "cleared"
        )
    finally:
        upstream.release.set()
        response = await asyncio.wait_for(live, 2)
    assert response.status_code == 200 and "answer-1" in response.text
    assert (await activity(api))["replay"]["entries"] == 0


async def test_clearing_pending_answer_keeps_generation_outcome(
    api, upstream, monkeypatch
):
    monkeypatch.setattr(replay_store, "keep_receiving", True)
    await disconnect(STREAM)
    upstream.release.set()
    async with asyncio.timeout(2):
        while (await activity(api))["active"]:
            await asyncio.sleep(0)
    patch = await api.patch(
        "/api/replay", headers=ADMIN, json={"keep_receiving": False}
    )
    assert patch.json()["pending"] == 1
    assert (await api.delete("/api/replay", headers=ADMIN)).json() == {"cleared": 1}
    item = (await activity(api))["items"][0]
    assert item["status"] == "success" and item["delivery_status"] == "cleared"
    fresh = await api.post(STREAM, json=BODY)
    assert "prefix-2" in fresh.text
