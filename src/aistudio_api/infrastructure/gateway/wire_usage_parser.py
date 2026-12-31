"""Usage metadata parser for AI Studio wire response chunks."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import suppress
from contextvars import ContextVar

from aistudio_api.infrastructure.gateway.auxiliary_parser import coerce_int
from aistudio_api.infrastructure.gateway.wire_spec import (
    WIRE_CHUNK_USAGE_INDEX,
    WIRE_FIRST_CANDIDATE_SOURCES_PATH,
    WIRE_USAGE_CACHED_TOKENS,
    WIRE_USAGE_PROMPT_DETAILS,
    WIRE_USAGE_PROMPT_TOKENS,
    WIRE_USAGE_REASONING_TOKENS,
    WIRE_USAGE_TOOL_TOKENS,
    WIRE_USAGE_TOTAL_TOKENS,
    WIRE_USAGE_VISIBLE_COMPLETION,
)

_COUNT_FIELDS = (
    WIRE_USAGE_PROMPT_TOKENS,
    WIRE_USAGE_VISIBLE_COMPLETION,
    WIRE_USAGE_TOTAL_TOKENS,
    WIRE_USAGE_CACHED_TOKENS,
    WIRE_USAGE_TOOL_TOKENS,
    WIRE_USAGE_REASONING_TOKENS,
)

usage_observer: ContextVar[Callable[[int], None] | None] = ContextVar(
    "usage_observer", default=None
)
source_observer: ContextVar[Callable[[int], None] | None] = ContextVar(
    "source_observer", default=None
)


def observe_completion(count: int, previous: dict[str, object] | None) -> None:
    observer = usage_observer.get()
    if observer is None:
        return
    offset = previous.get("completion_tokens") if previous else None
    with suppress(Exception):
        observer(count + (offset if isinstance(offset, int) else 0))


def _observe_sources(chunk: object) -> None:
    observer = source_observer.get()
    if observer is None:
        return
    # Only forward the count from the first candidate's grounding metadata.
    sources = chunk
    for index in WIRE_FIRST_CANDIDATE_SOURCES_PATH:
        if not isinstance(sources, list) or len(sources) <= index:
            return
        sources = sources[index]
    if isinstance(sources, list) and sources:
        with suppress(Exception):
            observer(len(sources))


def _chunk_usage(chunk: object) -> object:
    if isinstance(chunk, list) and len(chunk) > WIRE_CHUNK_USAGE_INDEX:
        return chunk[WIRE_CHUNK_USAGE_INDEX]
    return None


class UsageAccumulator:
    """Merge partial cumulative snapshots within one generation round."""

    def __init__(self) -> None:
        self._counts: dict[int, int] = {}
        self._prompt_details: object = None

    def consume_chunk(self, chunk: object) -> int | None:
        """Observe a consumed frame once, returning progress only on output frames."""
        _observe_sources(chunk)
        return self.update(_chunk_usage(chunk))

    def update(self, raw: object) -> int | None:
        if not isinstance(raw, list):
            return None
        has_progress = False
        for index in _COUNT_FIELDS:
            if index >= len(raw):
                break
            try:
                count = coerce_int(raw[index])
            except ValueError:
                continue
            if count is None or count < 0:
                continue
            self._counts[index] = count
            if index in (WIRE_USAGE_VISIBLE_COMPLETION, WIRE_USAGE_REASONING_TOKENS):
                has_progress = True
        if len(raw) > WIRE_USAGE_PROMPT_DETAILS and isinstance(
            raw[WIRE_USAGE_PROMPT_DETAILS], (list, dict)
        ):
            self._prompt_details = raw[WIRE_USAGE_PROMPT_DETAILS]
        return self._completion() if has_progress else None

    def _completion(self) -> int | None:
        visible = self._counts.get(WIRE_USAGE_VISIBLE_COMPLETION)
        reasoning = self._counts.get(WIRE_USAGE_REASONING_TOKENS)
        if visible is None and reasoning is None:
            return None
        return (visible or 0) + (reasoning or 0)

    def snapshot(self) -> dict[str, object]:
        if not self._counts:
            return {}
        prompt = self._counts.get(WIRE_USAGE_PROMPT_TOKENS)
        completion = self._completion()
        total = self._counts.get(WIRE_USAGE_TOTAL_TOKENS)
        if total is None and prompt is not None and completion is not None:
            total = prompt + completion
        return {
            "prompt_tokens": prompt,
            "completion_tokens": completion,
            "total_tokens": total,
            "cached_tokens": self._counts.get(WIRE_USAGE_CACHED_TOKENS),
            "tool_tokens": self._counts.get(WIRE_USAGE_TOOL_TOKENS),
            "prompt_tokens_details": self._prompt_details,
            "completion_tokens_details": {
                "reasoning_tokens": self._counts.get(WIRE_USAGE_REASONING_TOKENS, 0),
                "visible_tokens": self._counts.get(WIRE_USAGE_VISIBLE_COMPLETION, 0),
            },
        }


def parse_usage_metadata(raw_usage: object) -> dict[str, object]:
    usage = UsageAccumulator()
    usage.update(raw_usage)
    return usage.snapshot()


def parse_chunk_usage(chunk: object) -> dict[str, object]:
    return parse_usage_metadata(_chunk_usage(chunk))


__all__ = [
    "WIRE_CHUNK_USAGE_INDEX",
    "WIRE_USAGE_CACHED_TOKENS",
    "WIRE_USAGE_PROMPT_DETAILS",
    "WIRE_USAGE_PROMPT_TOKENS",
    "WIRE_USAGE_REASONING_TOKENS",
    "WIRE_USAGE_TOOL_TOKENS",
    "WIRE_USAGE_TOTAL_TOKENS",
    "WIRE_USAGE_VISIBLE_COMPLETION",
    "UsageAccumulator",
    "observe_completion",
    "parse_chunk_usage",
    "parse_usage_metadata",
    "source_observer",
    "usage_observer",
]
