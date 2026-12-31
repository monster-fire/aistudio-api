"""Regression coverage for empty successful responses and nullable tool schemas."""

from __future__ import annotations

import json
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from aistudio_api.domain.errors import TransportError
from aistudio_api.domain.models import ModelOutput
from aistudio_api.infrastructure.gateway.client import AIStudioClient, PreparedRequest
from aistudio_api.infrastructure.gateway.schema_encoder import encode_schema_to_wire
from aistudio_api.infrastructure.gateway.wire_spec import SchemaIndex


async def _generate(monkeypatch, raw: bytes, *, stream: bool):
    client = AIStudioClient()
    request = PreparedRequest(url="https://example.test", headers={}, body="[]")

    async def send_stream(**kwargs):
        yield "status", 200
        yield "chunk", raw

    monkeypatch.setattr(client.session, "send_streaming_request", send_stream)
    monkeypatch.setattr(
        client.session, "send_request", AsyncMock(return_value=(200, raw))
    )
    if stream:
        return [
            event
            async for event in client.stream_generate_content(
                model="gemini-2.5-flash", prepared=request
            )
        ]
    return await client.generate_content(model="gemini-2.5-flash", prepared=request)


@pytest.mark.parametrize("stream", [True, False])
@pytest.mark.parametrize("raw", [b"", b" \n", b"[]", b"[[[[]]]]", b"bad gateway"])
async def test_empty_success_never_becomes_stop(monkeypatch, stream, raw):
    with pytest.raises(TransportError):
        await _generate(monkeypatch, raw, stream=stream)


@pytest.mark.parametrize(
    ("chunk", "event", "finish"),
    [
        ([None, [1, [], "Blocked"]], "finish_reason", 3),
        ([[[None, 2]]], "finish_reason", 2),
        ([None, None, [2, 0, 2]], "usage", 1),
        ([None] * 7 + ["response-1"], "response_id", 1),
        ([[[[[[None, None, None, ["weather", []]]], "model"]]]], "tool_calls", 1),
        ([[[[[[None, None, ["image/png", "YQ=="]]], "model"]]]], "images", 1),
    ],
)
async def test_nontext_success_signals_survive_both_paths(
    monkeypatch, chunk, event, finish
):
    raw = json.dumps([[chunk]]).encode()
    chunks = await _generate(monkeypatch, raw, stream=True)
    assert isinstance(chunks, list)
    events = dict(chunks)
    assert events[event]
    assert events["finish_reason"] == finish
    result = await _generate(monkeypatch, raw, stream=False)
    assert isinstance(result, ModelOutput)
    if event == "finish_reason":
        assert result.candidates[0].finish_reason == finish
    elif event == "response_id":
        assert result.response_id == events[event]
    elif event == "usage":
        assert result.usage == events[event]
    else:
        assert result.has_content


def test_nullable_enum_preserves_intent_and_input():
    schema: dict[str, object] = {"enum": ["blue", None, "", "blue", "None", None]}
    original = deepcopy(schema)
    wire = encode_schema_to_wire(schema)
    assert wire[SchemaIndex.TYPE] == 1
    assert wire[SchemaIndex.NULLABLE] is True
    assert wire[SchemaIndex.ENUM] == ["blue", "", "None"]
    assert schema == original


@pytest.mark.parametrize("combiner", ["anyOf", "oneOf", "any_of", "one_of"])
def test_nullable_union_preserves_ref_constraints_and_parent_description(combiner):
    schema = {
        "$defs": {"color": {"type": "string", "enum": ["red", "red", "blue"]}},
        "description": "color",
        combiner: [{"type": "null"}, {"$ref": "#/$defs/color"}],
    }
    original = deepcopy(schema)
    assert encode_schema_to_wire(schema) == [1, None, "color", True, ["red", "blue"]]
    assert schema == original


def test_nullable_multi_branch_keeps_distinct_choices():
    wire = encode_schema_to_wire(
        {"anyOf": [{"type": "null"}, {"type": "string"}, {"type": "integer"}]}
    )
    assert wire[SchemaIndex.ANY_OF] == [[1], [3]]
    assert wire[SchemaIndex.NULLABLE] is True


def test_type_array_preserves_multiple_non_null_choices():
    schema: dict[str, object] = {"type": ["string", "integer", "null"]}
    wire = encode_schema_to_wire(schema)
    assert wire[SchemaIndex.NULLABLE] is True
    assert wire[SchemaIndex.ANY_OF] == [[1], [3]]


def test_parent_constraints_do_not_replace_child_constraints():
    wire = encode_schema_to_wire(
        {
            "maxLength": 12,
            "anyOf": [{"type": "string", "maxLength": 5}, {"type": "null"}],
        }
    )
    assert wire[SchemaIndex.NULLABLE] is True
    assert wire[SchemaIndex.MAX_LENGTH] == 12
    branches = wire[SchemaIndex.ANY_OF]
    assert isinstance(branches, list)
    assert branches[0][SchemaIndex.MAX_LENGTH] == 5


def test_explicit_nonnullable_and_not_null_take_priority():
    schema = {"type": ["integer", "null"], "enum": [1, None, 2, 1]}
    for override in ({"nullable": False}, {"not": {"type": "null"}}):
        wire = encode_schema_to_wire({**schema, **override})
        assert wire == [3, None, None, False, ["1", "2"]]
