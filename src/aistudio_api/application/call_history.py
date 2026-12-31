"""Persistent bounded call history store for API invocation inspection."""

from __future__ import annotations

import asyncio
import calendar
import contextlib
import json
import threading
import time
import uuid
from collections import deque
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TypedDict

from aistudio_api.application.request_activity import (
    AttemptDetail,
    GenerationActivity,
    current_activity,
)
from aistudio_api.config import resolve_call_history_file, settings
from aistudio_api.infrastructure.utils.common import atomic_write_text
from aistudio_api.infrastructure.utils.logger import get_logger

logger = get_logger("call_history")

MAX_CALL_HISTORY_RECORDS = 1000
CALL_HISTORY_RETENTION_MONTHS = 6
SLOW_REQUEST_MS = 60_000


class ModelCallSummary(TypedDict):
    requests: int
    success: int
    rate_limited: int
    errors: int
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    cached_tokens: int
    total_tokens: int
    last_used: str | None


def _retention_cutoff(now: datetime | None = None) -> datetime:
    current = now or datetime.now(UTC)
    if current.tzinfo is None:
        current = current.replace(tzinfo=UTC)
    current = current.astimezone(UTC)
    month_index = current.year * 12 + current.month - 1 - CALL_HISTORY_RETENTION_MONTHS
    year, month_index = divmod(month_index, 12)
    month = month_index + 1
    day = min(current.day, calendar.monthrange(year, month)[1])
    return current.replace(year=year, month=month, day=day)


@dataclass(slots=True)
class CallRecord:
    """Single upstream API invocation record."""

    id: str
    timestamp: str
    endpoint: str
    model: str
    account_id: str = ""
    account_name: str = ""
    auth_user: str = ""
    tier: str = ""
    status: str = "success"  # "success" | "rate_limited" | "error"
    http_status: int = 200
    stream: bool = False
    duration_ms: float = 0.0
    ttft_ms: float | None = None
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cached_tokens: int = 0
    total_tokens: int = 0
    finish_reason: str | None = None
    error_message: str = ""
    cooldown_seconds: int | None = None
    limit_unit: str = ""
    limit_value: int | None = None
    dimension: str = ""
    request_id: str = ""
    attempt_details: list[AttemptDetail] = field(default_factory=list)
    has_image: bool = False
    tool_count: int = 0
    source_count: int = 0
    tool_tokens: int | None = None
    generation_tokens_per_second: float | None = None
    preparation_ms: float | None = None
    wait_ms: float | None = None
    thinking_ms: float | None = None
    output_ms: float | None = None

    def set_timings(self, activity: GenerationActivity) -> None:
        """Split a history row at observed events, leaving unobserved phases unset."""
        if not activity.attempts or self.duration_ms <= 0:
            return
        # Successful stream duration/TTFT span retries. All other rows measure
        # only the current attempt, even when they share the same request ID.
        whole_stream = self.stream and self.status == "success"
        start = 0.0 if whole_stream else activity.attempt_start_ms
        first = activity.first_token_ms
        if whole_stream and first is not None and self.ttft_ms is not None:
            # The stream timer starts just after the activity observer.
            start = first - self.ttft_ms

        def offset(mark: float) -> float:
            return min(self.duration_ms, max(0.0, round(mark - start, 1)))

        sent = activity.upstream_ms
        if sent is None:
            self.preparation_ms = self.duration_ms
            return
        self.preparation_ms = offset(sent)
        if first is not None and first < sent:
            return
        received = offset(first) if first is not None else self.duration_ms
        self.wait_ms = round(received - self.preparation_ms, 1)
        if first is None or not self.stream:
            return
        if activity.first_token_kind == "thinking":
            if activity.first_body_ms is None:
                if activity.phase == "thinking":
                    self.thinking_ms = round(self.duration_ms - received, 1)
                return
            body = offset(activity.first_body_ms)
            self.thinking_ms = round(body - received, 1)
            received = body
        self.output_ms = round(self.duration_ms - received, 1)

    def matches_status(self, status: str, retried: set[str]) -> bool:
        if status == "slow":
            return self.duration_ms >= SLOW_REQUEST_MS
        if status == "retried":
            return self.request_id in retried
        if status == "timeout":
            # A previous timeout need not be the outcome of this attempt.
            last = self.attempt_details[-1].reason if self.attempt_details else None
            return self.http_status in (408, 504) or (
                self.status == "error"
                and (
                    "DEADLINE_EXCEEDED" in (last or "")
                    or "DEADLINE_EXCEEDED" in self.error_message
                )
            )
        return status in ("", "all", self.status)

    def recorded_since(self, since: datetime) -> bool:
        try:
            timestamp = datetime.fromisoformat(self.timestamp)
        except ValueError:
            return False
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        return timestamp >= since

    def recorded_before(self, until: datetime) -> bool:
        try:
            timestamp = datetime.fromisoformat(self.timestamp)
        except ValueError:
            return False
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        return timestamp < until

    def expired_before(self, cutoff: datetime) -> bool:
        try:
            timestamp = datetime.fromisoformat(self.timestamp)
        except ValueError:
            return False
        if timestamp.tzinfo is None:
            timestamp = timestamp.replace(tzinfo=UTC)
        return timestamp < cutoff

    def to_dict(self) -> dict[str, object]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, object]) -> CallRecord:
        def _as_int(val: object, default: int = 0) -> int:
            if val is None or isinstance(val, bool):
                return default
            try:
                return int(str(val))
            except (TypeError, ValueError):
                return default

        def _as_opt_int(val: object) -> int | None:
            if val is None or isinstance(val, bool):
                return None
            try:
                return int(str(val))
            except (TypeError, ValueError):
                return None

        def _as_float(val: object, default: float = 0.0) -> float:
            if val is None or isinstance(val, bool):
                return default
            try:
                return float(str(val))
            except (TypeError, ValueError):
                return default

        def _as_opt_float(val: object) -> float | None:
            if val is None or isinstance(val, bool):
                return None
            try:
                return float(str(val))
            except (TypeError, ValueError):
                return None

        record_id = str(raw.get("id") or uuid.uuid4().hex[:12])
        attempts = raw.get("attempt_details")
        return cls(
            id=record_id,
            request_id=str(raw.get("request_id") or record_id),
            attempt_details=[
                AttemptDetail(
                    _as_int(item.get("attempt")),
                    _as_float(item.get("duration_ms")),
                    str(item["reason"]) if item.get("reason") else None,
                )
                for item in (attempts if isinstance(attempts, list) else [])
                if isinstance(item, dict)
            ],
            has_image=raw.get("has_image") is True,
            tool_count=_as_int(raw.get("tool_count")),
            source_count=_as_int(raw.get("source_count")),
            tool_tokens=_as_opt_int(raw.get("tool_tokens")),
            generation_tokens_per_second=_as_opt_float(
                raw.get("generation_tokens_per_second")
            ),
            timestamp=str(raw.get("timestamp") or datetime.now(UTC).isoformat()),
            endpoint=str(raw.get("endpoint") or "generateContent"),
            model=str(raw.get("model") or ""),
            account_id=str(raw.get("account_id") or ""),
            account_name=str(raw.get("account_name") or ""),
            auth_user=str(raw.get("auth_user") or ""),
            tier=str(raw.get("tier") or ""),
            status=str(raw.get("status") or "success"),
            http_status=_as_int(raw.get("http_status"), 200),
            stream=bool(raw.get("stream", False)),
            duration_ms=_as_float(raw.get("duration_ms"), 0.0),
            ttft_ms=_as_opt_float(raw.get("ttft_ms")),
            preparation_ms=_as_opt_float(raw.get("preparation_ms")),
            wait_ms=_as_opt_float(raw.get("wait_ms")),
            thinking_ms=_as_opt_float(raw.get("thinking_ms")),
            output_ms=_as_opt_float(raw.get("output_ms")),
            prompt_tokens=_as_int(raw.get("prompt_tokens"), 0),
            completion_tokens=_as_int(raw.get("completion_tokens"), 0),
            reasoning_tokens=_as_int(raw.get("reasoning_tokens"), 0),
            cached_tokens=_as_int(raw.get("cached_tokens"), 0),
            total_tokens=_as_int(raw.get("total_tokens"), 0),
            finish_reason=(
                str(raw["finish_reason"]) if raw.get("finish_reason") else None
            ),
            error_message=str(raw.get("error_message") or ""),
            cooldown_seconds=_as_opt_int(raw.get("cooldown_seconds")),
            limit_unit=str(raw.get("limit_unit") or ""),
            limit_value=_as_opt_int(raw.get("limit_value")),
            dimension=str(raw.get("dimension") or ""),
        )


class CallHistoryStore:
    """In-memory ring buffer backed by bounded JSONL persistence."""

    def __init__(self, maxlen: int = MAX_CALL_HISTORY_RECORDS) -> None:
        self._maxlen = maxlen
        self._records: deque[CallRecord] = deque(maxlen=maxlen)
        self._lock = threading.Lock()
        self._loaded_path: Path | None = None
        self._dirty_count = 0
        self._last_saved = 0.0
        self._save_task: asyncio.Task[None] | None = None
        self._pending_append: list[CallRecord] = []
        self._persisted_lines = 0
        self.load()

    def _ensure_loaded(self) -> None:
        if not settings.persist_stats:
            return
        current_path = resolve_call_history_file()
        if self._loaded_path != current_path:
            self.load()

    def _prune_expired_locked(self, cutoff: datetime | None = None) -> int:
        boundary = cutoff or _retention_cutoff()
        retained = [rec for rec in self._records if not rec.expired_before(boundary)]
        removed = len(self._records) - len(retained)
        if removed:
            self._records = deque(retained, maxlen=self._maxlen)
            # Force compaction instead of appending past entries back to JSONL.
            self._persisted_lines = self._maxlen * 2 + 1
        return removed

    def load(self) -> None:
        if not settings.persist_stats:
            return
        path = resolve_call_history_file()
        needs_compaction = False
        with self._lock:
            self._records.clear()
            self._pending_append.clear()
            self._persisted_lines = 0
            self._loaded_path = path
            if not path.is_file():
                return
            try:
                cutoff = _retention_cutoff()
                with path.open(encoding="utf-8") as source:
                    for line in source:
                        text = line.strip()
                        if not text:
                            continue
                        self._persisted_lines += 1
                        try:
                            raw = json.loads(text)
                            if not isinstance(raw, dict):
                                continue
                            rec = CallRecord.from_dict(raw)
                        except Exception:
                            continue
                        if rec.expired_before(cutoff):
                            needs_compaction = True
                            continue
                        self._records.append(rec)
                if self._persisted_lines != len(self._records):
                    needs_compaction = True
                if needs_compaction:
                    self._persisted_lines = self._maxlen * 2 + 1
            except Exception as exc:
                needs_compaction = False
                logger.warning("读取调用记录文件 %s 失败: %s", path, exc)
        if needs_compaction:
            self._schedule_save(immediate=True)

    def _flush_sync(self) -> None:
        if not settings.persist_stats:
            return
        path = resolve_call_history_file()
        with self._lock:
            can_append = (
                self._loaded_path == path
                and self._pending_append
                and self._persisted_lines > 0
                and self._persisted_lines + len(self._pending_append)
                <= self._maxlen * 2
                and path.is_file()
            )
            if can_append:
                append_lines = [
                    json.dumps(rec.to_dict(), ensure_ascii=False)
                    for rec in self._pending_append
                ]
                self._pending_append.clear()
                self._dirty_count = 0
                self._last_saved = time.time()
                self._persisted_lines += len(append_lines)
                snapshot: list[str] | None = None
            else:
                snapshot = [
                    json.dumps(rec.to_dict(), ensure_ascii=False)
                    for rec in self._records
                ]
                append_lines = None
                self._pending_append.clear()
                self._dirty_count = 0
                self._last_saved = time.time()
                self._loaded_path = path
                self._persisted_lines = len(snapshot)
        try:
            if append_lines is not None:
                with path.open("a", encoding="utf-8") as fh:
                    fh.write("\n".join(append_lines) + "\n")
            elif snapshot is not None:
                body = "\n".join(snapshot) + ("\n" if snapshot else "")
                atomic_write_text(path, body)
        except Exception as exc:
            logger.warning("持久化调用记录到 %s 失败: %s", path, exc)

    def _schedule_save(self, *, immediate: bool = False) -> None:
        if not settings.persist_stats:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            self._flush_sync()
            return

        if immediate:
            if self._save_task is not None and not self._save_task.done():
                self._save_task.cancel()
            self._save_task = loop.create_task(asyncio.to_thread(self._flush_sync))
            return

        if time.time() - self._last_saved >= 5.0 and self._dirty_count >= 5:
            if self._save_task is None or self._save_task.done():
                self._save_task = loop.create_task(asyncio.to_thread(self._flush_sync))
            return

        if self._save_task is not None and not self._save_task.done():
            return

        async def _delayed() -> None:
            await asyncio.sleep(1.5)
            await asyncio.to_thread(self._flush_sync)

        self._save_task = loop.create_task(_delayed())

    def record(
        self,
        *,
        endpoint: str,
        model: str,
        status: str = "success",
        http_status: int = 200,
        stream: bool = False,
        duration_ms: float = 0.0,
        ttft_ms: float | None = None,
        account_id: str = "",
        account_name: str = "",
        auth_user: str = "",
        tier: str = "",
        usage: dict[str, object] | None = None,
        finish_reason: str | None = None,
        error_message: str = "",
        cooldown_seconds: int | None = None,
        limit_unit: str = "",
        limit_value: int | None = None,
        dimension: str = "",
    ) -> CallRecord:
        self._ensure_loaded()
        pt = 0
        ct = 0
        rt = 0
        cached = 0
        tt = 0
        if usage:
            pt = int(str(usage.get("prompt_tokens") or 0))
            ct = int(str(usage.get("completion_tokens") or 0))
            tt = int(str(usage.get("total_tokens") or 0))
            details = usage.get("completion_tokens_details")
            if isinstance(details, dict):
                rt = int(str(details.get("reasoning_tokens") or 0))
            cached = int(str(usage.get("cached_tokens") or 0))
            if tt == 0:
                tt = pt + ct

        clean_model = model.removeprefix("models/")
        activity = current_activity.get()
        # Each history row has its own key, including multiple attempts on the same generation.
        record_id = uuid.uuid4().hex[:12]
        tool_tokens = usage.get("tool_tokens") if usage else None
        rec = CallRecord(
            id=record_id,
            request_id=activity.id if activity else record_id,
            attempt_details=list(activity.attempt_details) if activity else [],
            has_image=bool(activity and activity.has_image),
            tool_count=activity.tool_count if activity else 0,
            source_count=activity.source_count if activity else 0,
            tool_tokens=tool_tokens if isinstance(tool_tokens, int) else None,
            generation_tokens_per_second=activity.generation_tokens_per_second
            if activity
            else None,
            timestamp=datetime.now(UTC).isoformat(),
            endpoint=endpoint,
            model=clean_model,
            account_id=account_id,
            account_name=account_name,
            auth_user=auth_user,
            tier=tier,
            status=status,
            http_status=http_status,
            stream=stream,
            duration_ms=round(max(0.0, duration_ms), 1),
            ttft_ms=round(max(0.0, ttft_ms), 1) if ttft_ms is not None else None,
            prompt_tokens=pt,
            completion_tokens=ct,
            reasoning_tokens=rt,
            cached_tokens=cached,
            total_tokens=tt,
            finish_reason=finish_reason,
            error_message=error_message[:500] if error_message else "",
            cooldown_seconds=cooldown_seconds,
            limit_unit=limit_unit,
            limit_value=limit_value,
            dimension=dimension,
        )
        if activity:
            rec.set_timings(activity)
        pruned = 0
        with self._lock:
            pruned = self._prune_expired_locked()
            self._records.append(rec)
            if not settings.persist_stats:
                return rec
            self._pending_append.append(rec)
            self._dirty_count += 1
        self._schedule_save(
            immediate=pruned > 0 or status in ("rate_limited", "error")
        )
        return rec

    def query(
        self,
        *,
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        model: str | None = None,
        account_id: str | None = None,
        search: str | None = None,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> dict[str, object]:
        self._ensure_loaded()
        with self._lock:
            pruned = self._prune_expired_locked()
            all_items = list(reversed(self._records))
        if pruned:
            self._schedule_save(immediate=True)

        distinct_models = sorted({r.model for r in all_items if r.model})
        account_map: dict[str, dict[str, str]] = {}
        for r in all_items:
            if r.account_id and r.account_id not in account_map:
                account_map[r.account_id] = {
                    "id": r.account_id,
                    "name": r.account_name or r.account_id,
                    "auth_user": r.auth_user,
                }

        norm_status = (status or "").strip().lower()
        norm_model = (model or "").strip().removeprefix("models/").lower()
        norm_acc = (account_id or "").strip()
        norm_search = (search or "").strip().casefold()

        # Earlier rows only knew about attempts already finished at write time.
        # Group before applying account/time filters, even if retries switched accounts.
        retried: set[str] = set()
        if norm_status == "retried":
            retried = {
                rec.request_id
                for rec in all_items
                if any(detail.attempt > 1 for detail in rec.attempt_details)
            }

        filtered: list[CallRecord] = []
        for rec in all_items:
            if not rec.matches_status(norm_status, retried):
                continue
            if since is not None and not rec.recorded_since(since):
                continue
            if until is not None and not rec.recorded_before(until):
                continue
            if norm_model and rec.model.lower() != norm_model:
                continue
            if norm_acc and rec.account_id != norm_acc:
                continue
            if norm_search:
                hay = " ".join(
                    (
                        rec.id,
                        rec.request_id,
                        rec.model,
                        rec.account_id,
                        rec.account_name,
                        rec.endpoint,
                        rec.error_message,
                        str(rec.http_status),
                    )
                ).casefold()
                if norm_search not in hay:
                    continue
            filtered.append(rec)

        total = len(filtered)
        success_count = sum(1 for r in filtered if r.status == "success")
        rl_count = sum(1 for r in filtered if r.status == "rate_limited")
        err_count = sum(1 for r in filtered if r.status == "error")
        prompt_tokens = sum(r.prompt_tokens for r in filtered)
        completion_tokens = sum(r.completion_tokens for r in filtered)
        reasoning_tokens = sum(r.reasoning_tokens for r in filtered)
        cached_tokens = sum(r.cached_tokens for r in filtered)
        total_tokens = sum(r.total_tokens for r in filtered)
        durations = [r.duration_ms for r in filtered if r.duration_ms > 0]
        ttfts = [r.ttft_ms for r in filtered if r.ttft_ms is not None and r.ttft_ms > 0]
        model_summaries: dict[str, ModelCallSummary] = {}
        for rec in filtered:
            summary = model_summaries.setdefault(
                rec.model,
                {
                    "requests": 0,
                    "success": 0,
                    "rate_limited": 0,
                    "errors": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "reasoning_tokens": 0,
                    "cached_tokens": 0,
                    "total_tokens": 0,
                    "last_used": rec.timestamp,
                },
            )
            summary["requests"] += 1
            if rec.status == "success":
                summary["success"] += 1
            elif rec.status == "rate_limited":
                summary["rate_limited"] += 1
            elif rec.status == "error":
                summary["errors"] += 1
            summary["prompt_tokens"] += rec.prompt_tokens
            summary["completion_tokens"] += rec.completion_tokens
            summary["reasoning_tokens"] += rec.reasoning_tokens
            summary["cached_tokens"] += rec.cached_tokens
            summary["total_tokens"] += rec.total_tokens

        safe_limit = max(1, min(200, limit))
        safe_offset = max(0, offset)
        page_items = [
            rec.to_dict() for rec in filtered[safe_offset : safe_offset + safe_limit]
        ]

        return {
            "total": total,
            "limit": safe_limit,
            "offset": safe_offset,
            "items": page_items,
            "summary": {
                "total": total,
                "success": success_count,
                "rate_limited": rl_count,
                "error": err_count,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "reasoning_tokens": reasoning_tokens,
                "cached_tokens": cached_tokens,
                "total_tokens": total_tokens,
                "avg_duration_ms": round(sum(durations) / len(durations), 1)
                if durations
                else 0.0,
                "avg_ttft_ms": round(sum(ttfts) / len(ttfts), 1) if ttfts else None,
            },
            "models": distinct_models,
            "model_summaries": model_summaries,
            "accounts": list(account_map.values()),
        }

    def clear(self, *, persist: bool = True) -> int:
        with self._lock:
            count = len(self._records)
            self._records.clear()
            self._pending_append.clear()
            self._persisted_lines = 0
            self._dirty_count = 0
        if persist and settings.persist_stats:
            path = resolve_call_history_file()
            with contextlib.suppress(Exception):
                if path.exists():
                    path.unlink()
        return count


call_history_store = CallHistoryStore()
