"""Bounded, opt-in delivery of Gemini HTTP responses across a disconnect.

A live reader has backpressure and exclusive ownership. Only an orphaned
generation can be claimed by a retry. All state is local to one event loop.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from anyio import CancelScope
from fastapi import HTTPException, Request, Response
from fastapi.responses import StreamingResponse
from starlette.types import Message, Receive, Scope, Send

from aistudio_api.api.dependencies import _extract_request_token
from aistudio_api.api.response_models import GeminiGenerateContentResponse
from aistudio_api.api.schemas import GeminiGenerateContentRequest
from aistudio_api.api.sse import format_json_error, format_sse_error
from aistudio_api.application.request_activity import Delivery, current_delivery
from aistudio_api.config import settings
from aistudio_api.infrastructure.config import get_configured_api_keys

ResponseFactory = Callable[
    [], Awaitable[GeminiGenerateContentResponse | StreamingResponse]
]
Queue = asyncio.Queue[Message | Exception]


async def replay_scope(request: Request) -> bytes | None:
    """Runs after normal API authentication. Never share an anonymous bucket."""
    if (
        not settings.cache_replay
        or request.headers.get("x-aistudio-replay", "").lower() == "off"
    ):
        return None
    token = _extract_request_token(request)
    if not token or not (settings.api_keys or get_configured_api_keys()):
        return None
    return hashlib.sha256(
        json.dumps(
            [token, request.url.path, request.headers.get("idempotency-key")]
        ).encode()
    ).digest()


@dataclass(slots=True)
class _Entry:
    delivery: Delivery = field(default_factory=Delivery)
    frames: list[Message] = field(default_factory=list)
    size: int = 0
    cacheable: bool = True
    reader: Queue | None = None
    timer: asyncio.TimerHandle | None = None
    producer: asyncio.Task[None] | None = None


class ReplayStore:
    def __init__(
        self,
        *,
        ttl: float = 120,
        max_entries: int = 16,
        entry_bytes: int = 16 * 1024 * 1024,
        total_bytes: int = 64 * 1024 * 1024,
    ) -> None:
        self.ttl = ttl
        self.max_entries = max_entries
        self.entry_bytes = entry_bytes
        self.total_bytes = total_bytes
        self.keep_receiving = True
        self.max_detached = 4
        self._entries: dict[bytes, _Entry] = {}
        # Clearing cached frames must not lose ownership of live producers.
        self._producers: set[asyncio.Task[None]] = set()

    def _receiving_count(self) -> int:
        return sum(e.delivery.status == "receiving" for e in self._entries.values())

    def snapshot(self) -> dict[str, object]:
        entries = self._entries.values()
        return {
            "enabled": settings.cache_replay,
            "available": bool(settings.api_keys or get_configured_api_keys()),
            "keep_receiving": self.keep_receiving,
            "max_detached": self.max_detached,
            "entries": len(entries),
            "max_entries": self.max_entries,
            "bytes": sum(e.size for e in entries),
            "total_bytes": self.total_bytes,
            "entry_bytes": self.entry_bytes,
            "detached": self._receiving_count(),
            "pending": sum(e.delivery.status == "pending" for e in entries),
            "ttl_seconds": self.ttl,
        }

    async def configure(
        self,
        *,
        enabled: bool | None = None,
        keep_receiving: bool | None = None,
        max_detached: int | None = None,
    ) -> None:
        if enabled is not None:
            settings.cache_replay = enabled
        if keep_receiving is not None:
            self.keep_receiving = keep_receiving
        if max_detached is not None:
            # Lowering the limit only gates new work.
            self.max_detached = max_detached
        if not settings.cache_replay:
            await self.clear()
        elif not self.keep_receiving:
            jobs = []
            for key, entry in list(self._entries.items()):
                if entry.delivery.status == "receiving":
                    self._stop(key, entry, "cancelled", "已关闭断线续收")
                    if entry.producer:
                        jobs.append(entry.producer)
            await asyncio.gather(*jobs, return_exceptions=True)

    async def clear(self) -> int:
        """Drop replay eligibility immediately, without stopping live output."""
        entries = list(self._entries.items())
        jobs = []
        for key, entry in entries:
            if entry.delivery.detached:
                self._stop(key, entry, "cleared", "已清空回放缓存")
                if entry.producer:
                    jobs.append(entry.producer)
            else:
                entry.delivery.reason = "已清空回放缓存"
                self._discard(key, entry)
        await asyncio.gather(*jobs, return_exceptions=True)
        return len(entries)

    def _discard(self, key: bytes, entry: _Entry) -> None:
        if self._entries.get(key) is entry:
            del self._entries[key]
        if entry.timer:
            entry.timer.cancel()
            entry.timer = None
        entry.frames.clear()
        entry.size = 0
        entry.cacheable = False
        entry.delivery.detached = False
        entry.delivery.expires_at = None

    def _stop(self, key: bytes, entry: _Entry, status: str, reason: str) -> None:
        entry.delivery.status = status
        entry.delivery.reason = reason
        self._discard(key, entry)
        if entry.producer and not entry.producer.done():
            entry.producer.cancel()

    def _producer_done(
        self, key: bytes, entry: _Entry, task: asyncio.Task[None]
    ) -> None:
        self._producers.discard(task)
        if not task.cancelled():
            return
        # Even a producer cancelled before its first await must wake its reader.
        if entry.delivery.status in ("sending", "receiving", "replaying"):
            entry.delivery.status = "cancelled"
            entry.delivery.reason = entry.delivery.reason or "生成已取消"
        self._discard(key, entry)
        if entry.reader is not None:
            if entry.reader.full():
                entry.reader.get_nowait()
            entry.reader.put_nowait(HTTPException(503, detail="Generation cancelled"))

    async def cancel_detached(self, activity_id: str) -> bool:
        for key, entry in list(self._entries.items()):
            if (
                entry.delivery.detached
                and entry.delivery.succeeded is None
                and entry.delivery.activity_id == activity_id
            ):
                self._stop(key, entry, "cancelled", "已手动取消后台生成")
                if entry.producer:
                    await asyncio.gather(entry.producer, return_exceptions=True)
                return True
        return False

    async def close(self) -> None:
        for key, entry in list(self._entries.items()):
            entry.delivery.status = "cancelled"
            entry.delivery.reason = "服务正在关闭"
            self._discard(key, entry)
        for producer in self._producers:
            producer.cancel()
        await asyncio.gather(*self._producers, return_exceptions=True)

    async def _publish(self, key: bytes, entry: _Entry, frame: Message) -> None:
        body = frame.get("body", b"")
        if entry.cacheable and body not in (b"\n", b": keepalive\n\n"):
            if (
                entry.size + len(body) > self.entry_bytes
                or len(entry.frames) >= 8192
                or sum(e.size for e in self._entries.values()) + len(body)
                > self.total_bytes
            ):
                # Oversized results still reach a connected reader.
                entry.delivery.reason = "超过回放缓存容量上限"
                self._discard(key, entry)
            else:
                entry.frames.append(frame)
                entry.size += len(body)
        if entry.reader is not None:
            await entry.reader.put(frame)
        elif not entry.cacheable:
            raise asyncio.CancelledError

    async def _produce(
        self, key: bytes, entry: _Entry, factory: ResponseFactory
    ) -> None:
        current_delivery.set(entry.delivery)
        try:
            response = await _response(factory)
            # Only the reader owns the real socket and listens for disconnect.
            await response(
                {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"}},
                _no_receive,
                lambda frame: self._publish(key, entry, frame),
            )
        except Exception as exc:
            entry.delivery.succeeded = False
            if entry.reader is not None:
                await entry.reader.put(exc)
        if not entry.delivery.succeeded:
            entry.delivery.status = "failed"
            entry.delivery.reason = "生成或交付失败"
            self._discard(key, entry)
        elif entry.delivery.detached:
            entry.delivery.status = "pending"

    def attach(
        self, key: bytes, factory: ResponseFactory
    ) -> tuple[_Entry, Queue, tuple[Message, ...]]:
        entry = self._entries.get(key)
        if entry and entry.delivery.succeeded is False:
            self._discard(key, entry)
            entry = None
        if entry and not entry.delivery.detached:
            entry = _Entry(cacheable=False)
            entry.delivery.reason = "相同请求仍在线，独立生成"
        elif entry:
            if entry.timer:
                entry.timer.cancel()
                entry.timer = None
            entry.delivery.detached = False
            entry.delivery.status = "replaying"
            entry.delivery.expires_at = None
            entry.delivery.replay_count += 1
        elif not settings.cache_replay or len(self._entries) >= self.max_entries:
            entry = _Entry(cacheable=False)
            entry.delivery.reason = (
                "回放缓存条数已达上限" if settings.cache_replay else "已关闭回放"
            )
        else:
            entry = _Entry()
            self._entries[key] = entry
        reader: Queue = asyncio.Queue(maxsize=1)
        entry.reader = reader
        prefix = tuple(entry.frames)
        if entry.producer is None:
            entry.producer = asyncio.create_task(self._produce(key, entry, factory))
            self._producers.add(entry.producer)
            entry.producer.add_done_callback(
                lambda task: self._producer_done(key, entry, task)
            )
        return entry, reader, prefix

    def _detach(self, key: bytes, entry: _Entry) -> bool:
        """Only unfinished work needs a background slot."""
        delivery = entry.delivery
        if not entry.cacheable:
            return False
        if not delivery.upstream_started:
            delivery.reason = "上游请求尚未开始"
        elif not delivery.succeeded and not self.keep_receiving:
            delivery.reason = "已关闭断线续收"
        elif not delivery.succeeded and self._receiving_count() >= self.max_detached:
            delivery.reason = "后台续收数量已达上限"
        else:
            delivery.detached = True
            delivery.status = "pending" if delivery.succeeded else "receiving"
            delivery.expires_at = time.monotonic() + self.ttl
            entry.timer = asyncio.get_running_loop().call_later(
                self.ttl, self._stop, key, entry, "expired", "回放已过期"
            )
            return True
        return False

    async def release(self, key: bytes, entry: _Entry, delivered: bool) -> None:
        reader, entry.reader = entry.reader, None
        if reader and not reader.empty():
            reader.get_nowait()  # unblock a producer waiting for its former reader
        delivery = entry.delivery
        if delivery.status in ("sending", "replaying"):
            if delivery.succeeded is False:
                delivery.status = "failed"
                delivery.reason = "生成或交付失败"
            elif delivered:
                delivery.status = "replayed" if delivery.replay_count else "delivered"
            elif self._detach(key, entry):
                return
            else:
                delivery.status = "cancelled"
        self._discard(key, entry)
        if entry.producer:
            if not delivered:
                entry.producer.cancel()
            await asyncio.gather(entry.producer, return_exceptions=True)


replay_store = ReplayStore()


async def _no_receive() -> Message:
    await asyncio.Future()
    raise AssertionError("unreachable")


async def _response(factory: ResponseFactory) -> Response:
    result = await factory()
    if isinstance(result, GeminiGenerateContentResponse):
        return Response(
            result.model_dump_json(by_alias=True), media_type="application/json"
        )
    return result


class ReplayResponse(Response):
    """Forward original ASGI frames. A successful final send consumes the entry."""

    def __init__(self, key: bytes, factory: ResponseFactory) -> None:
        super().__init__()
        self.key = key
        self.factory = factory

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        entry, reader, prefix = replay_store.attach(self.key, self.factory)
        delivered = False
        started = False

        async def forward() -> None:
            nonlocal delivered, started
            cached = iter(prefix)
            is_sse = False
            while True:
                frame = next(cached, None)
                if frame is None:
                    frame = await reader.get()
                if isinstance(frame, Exception):
                    if not started:
                        raise frame
                    error = (
                        format_sse_error(frame) if is_sse else format_json_error(frame)
                    )
                    await send({"type": "http.response.body", "body": error.encode()})
                    return
                if frame["type"] == "http.response.start":
                    started = True
                    content_type = dict(frame["headers"]).get(b"content-type", b"")
                    is_sse = content_type.startswith(b"text/event-stream")
                    if entry.cacheable or entry.delivery.replay_count:
                        replay = b"hit" if entry.delivery.replay_count else b"miss"
                        headers = [*frame["headers"], (b"x-aistudio-replay", replay)]
                        frame = {**frame, "headers": headers}
                await send(frame)
                if frame["type"] == "http.response.body" and not frame.get("more_body"):
                    delivered = True
                    return

        async def disconnect() -> None:
            while (await receive())["type"] != "http.disconnect":
                pass

        writer = asyncio.create_task(forward())
        listener = asyncio.create_task(disconnect())
        try:
            await asyncio.wait((writer, listener), return_when=asyncio.FIRST_COMPLETED)
            if writer.done():
                await writer
            else:
                writer.cancel()
                await asyncio.gather(writer, return_exceptions=True)
                if not started:
                    # BaseHTTPMiddleware expects a response even when the
                    # client disappeared while waiting for the first byte.
                    await Response(status_code=499)(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                writer.cancel()
                listener.cancel()
                await asyncio.gather(writer, listener, return_exceptions=True)
                await replay_store.release(self.key, entry, delivered)


async def deliver(
    scope: bytes | None, req: GeminiGenerateContentRequest, factory: ResponseFactory
) -> GeminiGenerateContentResponse | Response:
    if not isinstance(scope, bytes):
        return await factory()
    digest = hashlib.sha256(scope)
    digest.update(req.model_dump_json(by_alias=True, exclude_none=True).encode())
    return ReplayResponse(digest.digest(), factory)
