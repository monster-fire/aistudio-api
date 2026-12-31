"""In-memory progress of actual generations, independent of persisted call history."""

from __future__ import annotations

import time
import uuid
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Literal

from aistudio_api.api.schemas import GeminiGenerateContentRequest
from aistudio_api.application.error_classifier import classify_gemini_error_payload
from aistudio_api.infrastructure.gateway.wire_usage_parser import (
    source_observer,
    usage_observer,
)


@dataclass(slots=True)
class Delivery:
    """A replay producer may continue after its HTTP reader disconnects."""

    detached: bool = False
    activity_id: str = ""
    succeeded: bool | None = None
    upstream_started: bool = False
    status: str = "sending"
    reason: str | None = None
    expires_at: float | None = None
    replay_count: int = 0


current_delivery: ContextVar[Delivery | None] = ContextVar("delivery", default=None)
current_activity: ContextVar[GenerationActivity | None] = ContextVar(
    "activity", default=None
)


@dataclass(frozen=True, slots=True)
class AttemptDetail:
    attempt: int
    duration_ms: float
    reason: str | None = None


@dataclass(slots=True)
class GenerationActivity:
    model: str
    stream: bool
    id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started_at: str = field(default_factory=lambda: datetime.now(UTC).isoformat())
    started: float = field(default_factory=time.monotonic)
    delivery: Delivery | None = field(default_factory=current_delivery.get)
    phase: str = "preparing"
    attempts: int = 0
    upstream_ms: float | None = None
    first_token_ms: float | None = None
    first_token_kind: str | None = None
    first_body_ms: float | None = None
    output_tokens: int | None = None
    finish_reason: str | None = None
    has_image: bool = False
    tool_count: int = 0
    source_count: int = 0
    tool_tokens: int | None = None
    attempt_details: list[AttemptDetail] = field(default_factory=list)
    _attempt_start: float = 0
    _first_sample: tuple[int, float] | None = None
    _last_count: int = 0
    generation_tokens_per_second: float | None = None
    status: str = "active"
    duration_ms: float | None = None

    def __post_init__(self) -> None:
        if self.delivery:
            self.delivery.activity_id = self.id
        _active[self.id] = self

    @classmethod
    def for_request(
        cls, model: str, req: GeminiGenerateContentRequest, *, stream: bool
    ) -> GenerationActivity:
        has_image = any(
            media and (media.mimeType or "").lower().startswith("image/")
            for content in req.contents
            for part in content.parts
            for media in (part.inlineData, part.fileData)
        )
        return cls(model, stream, has_image=has_image)

    @contextmanager
    def observe(self) -> Iterator[None]:
        """Bind observers only during generation, never across a yield to a consumer."""
        active = current_activity.set(self)
        counts = usage_observer.set(self.sample_usage if self.stream else None)
        sources = source_observer.set(self._add_sources)
        try:
            yield
        finally:
            source_observer.reset(sources)
            usage_observer.reset(counts)
            current_activity.reset(active)

    def _add_sources(self, count: int) -> None:
        self.source_count += count

    def sample_usage(self, count: int) -> None:
        """Derive a rate only from advancing, cumulative upstream counters."""
        if count <= self._last_count:
            return
        self._last_count = count
        now = time.monotonic()
        if self._first_sample is None:
            self._first_sample = count, now
            return
        initial_count, initial_time = self._first_sample
        duration = now - initial_time
        if duration >= 0.1:
            self.generation_tokens_per_second = round(
                (count - initial_count) / duration, 2
            )

    def end_attempt(self, exc: Exception | None = None) -> None:
        if self.attempts <= len(self.attempt_details):
            return
        reason = None
        if exc is not None:
            # Never put request text, raw upstream bodies or credentials in activity.
            code, _, status = classify_gemini_error_payload(exc)
            reason = f"{code} {status}"
        duration = max(0, self.elapsed() - self._attempt_start)
        self.attempt_details.append(
            AttemptDetail(self.attempts, round(duration, 1), reason)
        )

    def completed(self, reason: str, usage: dict[str, object] | None) -> None:
        self.end_attempt()
        self.finish_reason = reason
        tool_tokens = usage.get("tool_tokens") if usage else None
        self.tool_tokens = tool_tokens if isinstance(tool_tokens, int) else None

    def elapsed(self) -> float:
        return (time.monotonic() - self.started) * 1000

    @property
    def attempt_start_ms(self) -> float:
        """Offset of the current attempt relative to this generation's start."""
        return self._attempt_start

    def preparing(self) -> None:
        self.end_attempt()
        self.attempts += 1
        self._attempt_start = self.elapsed()
        self.phase = "preparing"
        self.upstream_ms = None
        self._first_sample = None
        self._last_count = 0
        self.generation_tokens_per_second = None
        self.tool_count = self.source_count = 0

    def sent(self) -> None:
        if self.delivery:
            self.delivery.upstream_started = True
        self.upstream_ms = self.elapsed()
        self.phase = "waiting"

    def received(self, kind: str) -> None:
        if self.first_token_ms is None:
            self.first_token_ms = self.elapsed()
            self.first_token_kind = kind
        if kind == "body" and self.first_body_ms is None:
            self.first_body_ms = self.elapsed()
        self.phase = "thinking" if kind == "thinking" else "generating"

    def finish(
        self,
        status: Literal["success", "error", "aborted"],
        output_tokens: int | None = None,
    ) -> None:
        if self.status != "active":
            return
        self.end_attempt()
        self.duration_ms = self.elapsed()
        self.phase = "finished"
        self.status = status
        self.output_tokens = output_tokens
        if self.delivery:
            self.delivery.succeeded = status == "success"
        _active.pop(self.id, None)
        _recent.appendleft(self)

    def snapshot(self) -> dict[str, object]:
        elapsed = self.duration_ms if self.duration_ms is not None else self.elapsed()
        speed = None
        if (
            self.output_tokens
            and self.upstream_ms is not None
            and elapsed > self.upstream_ms
        ):
            speed = round(1000 * self.output_tokens / (elapsed - self.upstream_ms), 2)
        delivery = self.delivery
        expires = delivery.expires_at if delivery else None
        return {
            "id": self.id,
            "request_id": self.id,
            "model": self.model.removeprefix("models/"),
            "stream": self.stream,
            "started_at": self.started_at,
            "status": self.status,
            "phase": self.phase,
            "attempts": self.attempts,
            "attempt_details": [asdict(detail) for detail in self.attempt_details],
            "has_image": self.has_image,
            "tool_count": self.tool_count,
            "source_count": self.source_count,
            "tool_tokens": self.tool_tokens,
            "finish_reason": self.finish_reason,
            "elapsed_ms": elapsed,
            "upstream_ms": self.upstream_ms,
            "first_token_ms": self.first_token_ms,
            "first_token_kind": self.first_token_kind,
            "first_body_ms": self.first_body_ms,
            "output_tokens": self.output_tokens,
            "tokens_per_second": speed,
            "generation_tokens_per_second": self.generation_tokens_per_second,
            "detached": bool(delivery and delivery.detached),
            "delivery_status": delivery.status if delivery else None,
            "delivery_reason": delivery.reason if delivery else None,
            "replay_count": delivery.replay_count if delivery else 0,
            "expires_in_seconds": max(0.0, expires - time.monotonic())
            if expires is not None
            else None,
        }


# All mutations and reads occur in the service event loop, without I/O or awaits.
_active: dict[str, GenerationActivity] = {}
_recent: deque[GenerationActivity] = deque(maxlen=50)


def activity_snapshot() -> dict[str, object]:
    return {
        "active": len(_active),
        "items": [row.snapshot() for row in (*_active.values(), *_recent)],
    }


def clear_recent_activity() -> None:
    _recent.clear()
