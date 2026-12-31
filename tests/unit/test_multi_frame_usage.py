"""Per-field wire usage snapshots and request-scoped progress observers."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock

import pytest

from aistudio_api.infrastructure.gateway import wire_usage_parser
from aistudio_api.infrastructure.gateway.client import AIStudioClient, PreparedRequest
from aistudio_api.infrastructure.gateway.continuation import merge_continuation_usage
from aistudio_api.infrastructure.gateway.wire_parser import parse_text_output
from aistudio_api.infrastructure.gateway.wire_usage_parser import parse_usage_metadata


def _frame(counts=None, *, text="", finish=None, sources=None):
    candidate = [[[[None, text]], "model"] if text else None, finish]
    if sources is not None:
        candidate.extend([None] * 5 + [[None, sources]])
    if finish == 22:
        candidate.extend([None] * (8 - len(candidate)) + ["next"])
    return [[candidate], None, counts]


async def _generate(monkeypatch, *rounds, stream=True):
    client = AIStudioClient()
    model = "models/gemini-4-neon"
    prepared = PreparedRequest(
        url="https://example.test",
        headers={},
        body=json.dumps([model, [], None, []]),
    )
    responses = [json.dumps([frames]).encode() for frames in rounds]

    async def send_stream(**kwargs):
        yield "status", 200
        yield "chunk", responses.pop(0)

    monkeypatch.setattr(client.session, "send_streaming_request", send_stream)
    monkeypatch.setattr(
        client.session,
        "send_request",
        AsyncMock(side_effect=[(200, raw) for raw in responses]),
    )
    if not stream:
        result = await client.generate_content(model=model, prepared=prepared)
        return result.usage
    events = [
        event
        async for event in client.stream_generate_content(
            model=model, prepared=prepared
        )
    ]
    assert [name for name, _ in events if name != "body"] == [
        "finish_reason",
        "usage",
        "done",
    ]
    usage = dict(events)["usage"]
    assert isinstance(usage, dict)
    return usage


@pytest.mark.parametrize("stream", [False, True])
async def test_partial_frames_merge_latest_valid_snapshot(monkeypatch, stream):
    frames = [
        _frame([10, 2, None, 3, [[1, 10]], None, None, 6, None, 7]),
        _frame([None, 4], text="hello"),
        _frame([None, 4, None, 0]),
        _frame([False, -1, None, "bad", None, None, None, 1.5, None, -2]),
        _frame([None, None, 27], finish=1),
    ]
    usage = await _generate(monkeypatch, frames, stream=stream)
    assert usage["prompt_tokens"] == 10
    assert usage["prompt_tokens_details"] == [[1, 10]]
    assert usage["completion_tokens"] == 11
    assert usage["completion_tokens_details"] == {
        "visible_tokens": 4,
        "reasoning_tokens": 7,
    }
    assert usage["total_tokens"] == 27
    assert usage["cached_tokens"] == 0
    assert usage["tool_tokens"] == 6


def test_zero_overwrites_previous_value_and_recomputes_derived_total():
    raw = json.dumps(
        [[_frame([10, 4] + [None] * 7 + [2]), _frame([None, 0]), _frame([12])]]
    )
    usage = parse_text_output(raw).usage
    assert usage["completion_tokens"] == 2
    assert usage["total_tokens"] == 14
    assert parse_usage_metadata([None] * 7 + [0])["tool_tokens"] == 0
    assert parse_usage_metadata([None, False, -1, -3]) == {}


@pytest.mark.parametrize("stream", [False, True])
async def test_continuation_observes_each_frame_once(monkeypatch, stream):
    first = [
        _frame([10, 2, None, 4, None, None, None, 3], text="a"),
        _frame([None] * 9 + [5], finish=22),
    ]
    second = [
        _frame([10]),
        _frame([None, 0]),
        _frame([None, 3], text="b"),
        _frame([None, None, 13], finish=1),
    ]
    seen = []
    observer = wire_usage_parser.usage_observer
    token = observer.set(seen.append)
    try:
        usage = await _generate(monkeypatch, first, second, stream=stream)
    finally:
        observer.reset(token)
    assert seen == ([2, 7, 7, 10] if stream else [])
    assert usage["completion_tokens"] == 10
    assert usage["total_tokens"] == 20
    assert usage["tool_tokens"] == 3
    assert usage["cached_tokens"] == 4


def test_continuation_keeps_explicit_zero_cache_and_tool_counts():
    previous = parse_usage_metadata([10, 1, 11, 4, None, None, None, 3])
    current = parse_usage_metadata([10, 1, 11, 0, None, None, None, 0])
    merged = merge_continuation_usage(previous, current)
    assert merged and merged["tool_tokens"] == merged["cached_tokens"] == 0


@pytest.mark.parametrize("stream", [False, True])
async def test_output_only_continuation_keeps_original_prompt(monkeypatch, stream):
    first = [_frame([10, 2, 12, 4, [[1, 10]]], text="a", finish=22)]
    second = [_frame([None, 3], text="b", finish=1)]
    usage = await _generate(monkeypatch, first, second, stream=stream)
    assert usage["prompt_tokens"] == 10
    assert usage["prompt_tokens_details"] == [[1, 10]]
    assert usage["completion_tokens"] == 5
    assert usage["total_tokens"] == 15


def test_continuation_marker_needs_a_token_and_never_overrides_stop():
    marker = _frame(finish=22)
    marker[0][0][8] = None
    token_frame = _frame(finish=22)
    token_frame[0][0][1] = None

    def reason(*frames):
        return parse_text_output(json.dumps([frames])).candidates[0].finish_reason

    assert reason(marker) is None
    assert reason(token_frame) is None
    assert reason(_frame(finish=1), marker, token_frame) == 1
    assert reason(marker, token_frame) == 22


@pytest.mark.parametrize("stream", [False, True])
async def test_sources_are_counted_once_and_observer_errors_are_isolated(
    monkeypatch, stream
):
    frames = [
        _frame([3, 1], text="a", sources=[["first"], ["second"]]),
        _frame(sources="invalid"),
        _frame(sources={"invalid": True}),
        _frame([None, 3], text="bc", finish=1, sources=[["third"]]),
    ]
    seen = []

    def report(value):
        seen.append(value)
        raise ValueError("broken observer")

    source = wire_usage_parser.source_observer
    usage = wire_usage_parser.usage_observer
    source_token = source.set(report)
    usage_token = usage.set(report)
    try:
        result = await _generate(monkeypatch, frames, stream=stream)
    finally:
        source.reset(source_token)
        usage.reset(usage_token)
    assert result["completion_tokens"] == 3
    assert sorted(seen) == ([1, 1, 2, 3] if stream else [1, 2])
