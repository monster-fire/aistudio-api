"""Bounded, in-memory view of service logs for the management console."""

from __future__ import annotations

import logging
import re
import uuid
from collections import deque
from datetime import UTC, datetime

_MAX_MESSAGE = 2048
_POLL_PATHS = {"/health", "/stats", "/api/call-activity", "/api/call-records"}
_ANSI = re.compile(r"\x1b\[[0-9;]*[a-zA-Z]")
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w.-]+\.\w+")
_URL_CREDENTIALS = re.compile(r"(://)[^/\s@]*@")
_QUERY = re.compile(r"\?[^\s#]+")
_KEY_PATH = re.compile(r"(/api-keys/)[^?\s]+")
_SECRET = re.compile(
    r"""(?ix)
    (?:\b(?:authorization|(?:set-)?cookies?|[\w-]*sid|[\w-]*api[-_ ]?keys?|
        key|[\w-]*token|[\w-]*password|secret|proxy|auth_file|headers?|prompt|
        contents?|raw_body|request_body|response_body|payload|body|message|detail)\b|
        前缀|账号列表|邮箱|备注)
    ["']?\s*[:=]\s* | \bbearer\s+
    """
)
_INLINE_KEY = re.compile(r"\b(?:AIza[\w-]{12,}|sk-[\w-]{8,})")


def _redact(text: str) -> str:
    # Discard the whole tail of a sensitive field, including quoted values,
    # whitespace and additional cookies. Never cache the original LogRecord.
    text = _ANSI.sub("", text[: _MAX_MESSAGE + 1])
    if match := _SECRET.search(text):
        text = text[: match.end()] + "***"
    if "@" in text:
        text = _URL_CREDENTIALS.sub(r"\1***@", text)
        text = _EMAIL.sub("***", text)
    text = _KEY_PATH.sub(r"\1***", text)
    text = _QUERY.sub("?***", text)
    text = _INLINE_KEY.sub("***", text)
    text = " ".join(text.split())
    return text if len(text) <= _MAX_MESSAGE else text[: _MAX_MESSAGE - 1] + "…"


def _display_message(record: logging.LogRecord) -> str:
    template = record.msg
    if not isinstance(template, str):
        return ""
    args = record.args
    if isinstance(args, tuple) and args:
        # Validation and upstream exceptions may contain entire user inputs.
        # Keep the diagnostic type and status instead of their raw payloads.
        if template.endswith(": %s") and template.startswith(("上游", "探测子账号")):
            args = (*args[:-1], "***")
        safe_args: list[object] = []
        for arg in args:
            if isinstance(arg, BaseException):
                status = getattr(arg, "status_code", None) or getattr(
                    arg, "status", None
                )
                suffix = f" (HTTP {status})" if isinstance(status, int) else ""
                safe_args.append(type(arg).__name__ + suffix)
            elif isinstance(arg, str):
                safe_args.append(arg[: _MAX_MESSAGE + 1])
            elif isinstance(arg, (int, float)) or arg is None:
                safe_args.append(arg)
            else:
                safe_args.append("***")
        text = template % tuple(safe_args)
    elif args:
        return ""
    else:
        text = template
    if record.exc_info and record.exc_info[0]:
        text += " " + record.exc_info[0].__name__
    return _redact(text)


class RuntimeLogHandler(logging.Handler):
    """Logging serializes emit calls. Snapshots share its lock, never its I/O."""

    def __init__(self, capacity: int = 1000) -> None:
        super().__init__()
        self._items: deque[dict[str, object]] = deque(maxlen=capacity)
        self._cursor = 0
        self._stream_id = uuid.uuid4().hex

    def emit(self, record: logging.LogRecord) -> None:
        try:
            if record.name == "aistudio.dump" or record.name.startswith(
                "aistudio.dump."
            ):
                return
            if record.name.startswith("aistudio.waa.") and record.msg in (
                "%s",
                "[waa-signer] %s",
                "忽略非法的 waa-signer IPC 响应: %s (%s)",
            ):
                return
            if (
                record.name == "aistudio.server"
                and record.msg == "HTTP %s %s -> %d (%.1fms)"
                and isinstance(record.args, tuple)
                and len(record.args) == 4
                and record.args[1] in _POLL_PATHS
                and isinstance(record.args[2], int)
                and record.args[2] < 400
            ):
                return
            message = _display_message(record)
            if not message:
                return
            timestamp = datetime.fromtimestamp(record.created, UTC).isoformat(
                timespec="milliseconds"
            )
            self._cursor += 1
            self._items.append(
                {
                    "id": self._cursor,
                    "timestamp": timestamp,
                    "level": logging.getLevelName(record.levelno),
                    "logger": record.name.removeprefix("aistudio.")[:96],
                    "message": message,
                }
            )
        except Exception:
            # A broken format string must not interrupt a request or log recursively.
            return

    def snapshot(self, after: int, stream_id: str | None) -> dict[str, object]:
        self.acquire()
        try:
            reset = (
                (stream_id is not None and stream_id != self._stream_id)
                or after > self._cursor
                or (0 < after < self._cursor - len(self._items))
            )
            count = len(self._items) if reset else self._cursor - after
            items = list(self._items)[-count:] if count else []
            return {
                "items": items,
                "cursor": self._cursor,
                "stream_id": self._stream_id,
                "capacity": self._items.maxlen,
                "reset": reset,
                "level": logging.getLevelName(self.level),
            }
        finally:
            self.release()


runtime_logs = RuntimeLogHandler()
