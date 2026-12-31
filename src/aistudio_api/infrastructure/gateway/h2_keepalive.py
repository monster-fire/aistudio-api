"""TCP SO_KEEPALIVE options and isolated httpcore HTTP/2 PING keepalive patch."""

from __future__ import annotations

import os
import socket
import struct
import time
from inspect import iscoroutinefunction

import httpcore
from anyio import fail_after

from aistudio_api.infrastructure.utils.logger import get_logger

logger = get_logger("h2_keepalive")


def _read_ping_limit() -> int:
    try:
        return max(0, int(os.getenv("AISTUDIO_H2_MAX_SILENT_PINGS", "16")))
    except ValueError:
        return 16


# 上游长思考/长工具调用无数据时，每 25s 发送一次端到端 HTTP/2 PING 帧（穿透代理与 NAT），
# 防止中间代理或 Google GFE 在 60s~120s 静默期强制断连导致 502。
H2_PING_INTERVAL_SECONDS = 25.0
H2_MAX_SILENT_PINGS = _read_ping_limit()
_h2_ping_installed = False


def _build_keepalive_socket_options() -> list[tuple[int, int, int]]:
    """Build portable TCP SO_KEEPALIVE socket options for long-lived streams."""
    opts: list[tuple[int, int, int]] = [(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)]
    keepidle = getattr(socket, "TCP_KEEPIDLE", None) or getattr(
        socket, "TCP_KEEPALIVE", None
    )
    if isinstance(keepidle, int):
        opts.append((socket.IPPROTO_TCP, keepidle, 30))
    keepintvl = getattr(socket, "TCP_KEEPINTVL", None)
    if isinstance(keepintvl, int):
        opts.append((socket.IPPROTO_TCP, keepintvl, 10))
    keepcnt = getattr(socket, "TCP_KEEPCNT", None)
    if isinstance(keepcnt, int):
        opts.append((socket.IPPROTO_TCP, keepcnt, 6))
    return opts


def _record_read_failure(connection: object, exc: Exception) -> None:
    # A timeout for one request must not invalidate other multiplexed streams.
    if (
        isinstance(exc, httpcore.ReadTimeout)
        and len(getattr(connection, "_events", {})) > 1
    ):
        return
    connection._read_exception = exc  # type: ignore[attr-defined]
    connection._connection_error = True  # type: ignore[attr-defined]


def _install_http2_ping_keepalive() -> None:
    """Install RFC 9113 HTTP/2 PING keepalive into httpcore.AsyncHTTP2Connection.

    httpcore uses hyper-h2 but never emits HTTP/2 PING frames during long silent
    reads (such as deep thinking or large buffered tool calls >120s), causing
    proxies, NATs, and Google GFE to drop idle tunnels with RemoteProtocolError.
    Slicing network reads at H2_PING_INTERVAL_SECONDS and sending a PING frame
    through the TLS stream under `_write_lock` resets application-layer idle
    timers end-to-end without background tasks or thread-safety hazards.
    """
    global _h2_ping_installed
    if _h2_ping_installed:
        return
    try:
        from h2.events import DataReceived, ResponseReceived, StreamEnded, StreamReset
        from httpcore._async import http2 as hc_http2
    except Exception as exc:
        logger.warning(
            "无法加载 httpcore._async.http2，跳过 HTTP/2 PING 保活补丁: %s", exc
        )
        return

    conn_cls = getattr(hc_http2, "AsyncHTTP2Connection", None)
    receive_stream_event = getattr(conn_cls, "_receive_stream_event", None)
    if (
        conn_cls is None
        or not iscoroutinefunction(receive_stream_event)
        or not iscoroutinefunction(getattr(conn_cls, "_read_incoming_data", None))
    ):
        logger.warning(
            "httpcore (%s) 缺少兼容的 HTTP/2 读取接口，跳过 PING 保活补丁",
            getattr(httpcore, "__version__", "unknown"),
        )
        _h2_ping_installed = True
        return
    if getattr(conn_cls, "_aistudio_h2_ping_installed", False):
        _h2_ping_installed = True
        return

    async def _receive_stream_event_with_timeout(
        self: object, request: httpcore.Request, stream_id: int
    ) -> object:
        # httpcore waits here for a single event belonging to this stream. Bound
        # the entire wait, including the shared read lock and unrelated frames.
        timeout = request.extensions.get("timeout", {}).get("read")
        if timeout is None:
            return await receive_stream_event(self, request, stream_id)
        try:
            with fail_after(float(timeout)):
                return await receive_stream_event(self, request, stream_id)
        except TimeoutError as exc:
            error = httpcore.ReadTimeout("Timed out waiting for HTTP/2 stream data")
            _record_read_failure(self, error)
            raise error from exc

    async def _read_incoming_data_with_ping(
        self: object, request: httpcore.Request
    ) -> list[object]:
        timeouts = request.extensions.get("timeout", {})
        total_timeout = timeouts.get("read", None)
        write_timeout = timeouts.get("write", 30.0)

        read_exc = getattr(self, "_read_exception", None)
        if read_exc is not None:
            raise read_exc

        deadline = (
            time.monotonic() + float(total_timeout)
            if total_timeout is not None
            else None
        )
        ping_seq = int(getattr(self, "_aistudio_ping_seq", 0))
        silent_pings = int(getattr(self, "_aistudio_silent_pings", 0))

        try:
            while True:
                remaining = (
                    deadline - time.monotonic() if deadline is not None else None
                )
                if remaining is not None and remaining <= 0:
                    raise httpcore.ReadTimeout("Timed out reading HTTP/2 stream")
                can_ping = silent_pings < H2_MAX_SILENT_PINGS and (
                    remaining is None or remaining > H2_PING_INTERVAL_SECONDS
                )
                slice_timeout = H2_PING_INTERVAL_SECONDS if can_ping else remaining

                try:
                    data = await self._network_stream.read(  # type: ignore[attr-defined]
                        self.READ_NUM_BYTES,  # type: ignore[attr-defined]
                        slice_timeout,
                    )
                except httpcore.ReadTimeout:
                    if not can_ping or (
                        deadline is not None and time.monotonic() >= deadline
                    ):
                        raise
                    if (
                        getattr(self, "_connection_terminated", None) is not None
                        or getattr(self, "_write_exception", None) is not None
                    ):
                        raise
                    ping_seq += 1
                    self._aistudio_ping_seq = ping_seq  # type: ignore[attr-defined]
                    silent_pings += 1
                    self._aistudio_silent_pings = silent_pings  # type: ignore[attr-defined]
                    opaque = struct.pack("!Q", ping_seq & 0xFFFFFFFFFFFFFFFF)
                    async with self._write_lock:  # type: ignore[attr-defined]
                        self._h2_state.ping(opaque)  # type: ignore[attr-defined]
                        outgoing = self._h2_state.data_to_send()  # type: ignore[attr-defined]
                        if outgoing:
                            await self._network_stream.write(  # type: ignore[attr-defined]
                                outgoing, write_timeout
                            )
                    continue

                if data == b"":
                    raise httpcore.RemoteProtocolError("Server disconnected")
                break
        except Exception as exc:
            _record_read_failure(self, exc)
            raise

        events = list(self._h2_state.receive_data(data))  # type: ignore[attr-defined]
        # PING ACK and other connection control frames are not response progress.
        if silent_pings and any(
            isinstance(
                event, (ResponseReceived, DataReceived, StreamEnded, StreamReset)
            )
            for event in events
        ):
            self._aistudio_silent_pings = 0  # type: ignore[attr-defined]
        return events

    conn_cls._read_incoming_data = _read_incoming_data_with_ping  # type: ignore[method-assign]
    conn_cls._receive_stream_event = _receive_stream_event_with_timeout  # type: ignore[method-assign]
    conn_cls._aistudio_h2_ping_installed = True
    _h2_ping_installed = True
