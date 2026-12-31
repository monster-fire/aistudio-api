"""Regression tests for the management console's in-memory application logs."""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import httpx
import pytest

from aistudio_api.api.app import app
from aistudio_api.config import settings
from aistudio_api.infrastructure.utils.logger import (
    get_log_level,
    get_logger,
    set_log_level,
    setup_logging,
)
from aistudio_api.infrastructure.utils.runtime_logs import (
    RuntimeLogHandler,
    runtime_logs,
)


def _logger(capacity: int = 10):
    handler = RuntimeLogHandler(capacity)
    logger = logging.Logger("aistudio.test", logging.DEBUG)
    logger.addHandler(handler)
    return logger, handler


def _items(handler: RuntimeLogHandler, after: int = 0):
    items = handler.snapshot(after, None)["items"]
    assert isinstance(items, list)
    return items


def test_cursor_overflow_and_process_restart():
    logger, handler = _logger(3)
    assert handler.snapshot(0, None)["items"] == []
    for i in range(5):
        logger.info("事件 %d", i)
    assert [row["id"] for row in _items(handler)] == [3, 4, 5]
    assert handler.snapshot(1, None)["reset"] is True
    assert handler.snapshot(2, None)["reset"] is False
    assert [row["message"] for row in _items(handler, 4)] == ["事件 4"]
    assert _items(handler, 5) == []
    for after, stream in [(100, None), (5, "other-process")]:
        result = handler.snapshot(after, stream)
        assert result["reset"] and result["items"] == _items(handler)


def test_concurrent_writers_and_bounded_messages():
    logger, handler = _logger(32)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: logger.info("event %d", n), range(250)))
    logger.error("x" * 100_000)
    rows = _items(handler)
    assert [row["id"] for row in rows] == list(range(220, 252))
    assert len(rows[-1]["message"]) <= 2048


@pytest.mark.parametrize(
    "line",
    [
        "Authorization: Bearer hidden-value",
        "Cookie: SID=hidden-value; SESSION=abc",
        "request X-Goog-Api-Key=hidden-value",
        "Set-Cookie: value=hidden-value; Path=/",
        'failed {"password": "hidden-value"}',
        "https://hidden-value:password@example.test/a?key=hidden-value",
        "GET /api-keys/hidden-value/rename",
        "proxy=socks5://user:hidden-value@127.0.0.1:1080",
        "用户 hidden-value@example.test",
        "创建 API Key: 备注=hidden-value, 前缀=hidden-value",
        "账号列表: hidden-value",
        "invalid payload: hidden-value",
        "failed raw_body=hidden-value",
        'request {"contents": [{"text":"hidden-value"}]}',
        'api_keys=["hidden-value"]',
        'cookies={"session": "hidden-value"}',
        "AISTUDIO_WEB_PASSWORD=hidden-value",
        "HTTP 400: path=/example, message=hidden-value",
        "model=demo, detail=hidden-value",
    ],
)
def test_redaction_before_storage(line):
    logger, handler = _logger()
    logger.warning(line)
    assert len(_items(handler)) == 1
    assert "hidden-value" not in json.dumps(_items(handler))


def test_raw_upstream_text_not_exposed_but_status_and_attempts_remain():
    logger, handler = _logger()
    logger.warning(
        "上游临时服务端错误 (HTTP %d)，切换账号重试 (%d/%d): %s",
        503,
        1,
        2,
        "hidden-value",
    )
    logger.warning("上游传输中断 (%d): %s", 502, "hidden-value")
    logger.warning("探测子账号 u/%s 权益等级返回 HTTP %d: %s", "1", 400, "hidden-value")
    rows = _items(handler)
    assert "hidden-value" not in json.dumps(rows)
    assert "503" in rows[0]["message"] and "1/2" in rows[0]["message"]
    assert "502" in rows[1]["message"] and "400" in rows[2]["message"]


def test_exception_and_dump_isolation():
    logger, handler = _logger()
    try:
        raise ValueError("hidden-value")
    except ValueError as exc:
        logger.exception("validation failed: %s", exc)
    logger.warning("retry attempt %d/%d", 2, 3)
    logger.error("bad format %d", "wrong")
    assert "ValueError" in _items(handler)[0]["message"]
    assert _items(handler)[1]["message"] == "retry attempt 2/3"
    assert "hidden-value" not in json.dumps(_items(handler))
    for name in ("aistudio.dump", "aistudio.dump.debug", "aistudio.waa.daemon"):
        raw = logging.Logger(name)
        raw.addHandler(handler)
        raw.info("%s", "hidden-value")
    assert len(_items(handler)) == 2


def test_reconfigure_once_and_exclude_access_and_debug_http_logs():
    original = get_log_level()
    try:
        setup_logging("DEBUG")
        setup_logging("DEBUG")
        start = int(str(runtime_logs.snapshot(0, None)["cursor"]))
        get_logger("server").debug("one debug entry")
        logging.getLogger("uvicorn.error").warning("one server warning")
        logging.getLogger("uvicorn.access").info("hidden-value")
        logging.getLogger("httpx").debug("hidden-value")
        set_log_level("WARNING")
        get_logger("server").info("not collected")
        rows = _items(runtime_logs, start)
        assert [row["message"] for row in rows] == [
            "one debug entry",
            "one server warning",
        ]
        assert runtime_logs.snapshot(0, None)["level"] == "WARNING"
    finally:
        set_log_level(original)


@pytest.fixture
async def client():
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


async def test_admin_only_incremental_and_no_self_logging(monkeypatch, client):
    monkeypatch.setattr(settings, "web_password", "test-admin")
    monkeypatch.setattr(settings, "api_keys", frozenset({"generation-key"}))
    url = "/api/runtime-logs"
    assert (await client.get(url)).status_code == 401
    assert (
        await client.get(url, headers={"x-api-key": "generation-key"})
    ).status_code == 401
    client.headers["Authorization"] = "Bearer test-admin"
    assert (await client.get(url, params={"after": -1})).status_code == 400
    assert (await client.get(url, params={"stream_id": "x" * 65})).status_code == 400
    with (
        patch(
            "aistudio_api.api.middlewares.is_dump_requests_enabled", return_value=True
        ),
        patch("aistudio_api.api.middlewares.dump_request_exchange") as dump,
    ):
        first = await client.get(url)
        assert first.status_code == 200
        assert first.headers["cache-control"] == "no-store"
        data = first.json()
        params = {"after": data["cursor"], "stream_id": data["stream_id"]}
        assert (await client.get(url, params=params)).json()["items"] == []
        get_logger("api.gemini").warning("重试 %d/%d", 1, 2)
        page = (await client.get(url, params=params)).json()
        assert page["cursor"] == data["cursor"] + 1
        (row,) = page["items"]
        assert row["message"] == "重试 1/2"
        assert row["level"] == "WARNING" and row["logger"] == "api.gemini"
        assert row["timestamp"].endswith("+00:00")
        dump.assert_not_called()


async def test_password_free_dashboard_and_spa_navigation(monkeypatch, client):
    monkeypatch.setattr(settings, "web_password", None)
    before = (await client.get("/api/runtime-logs")).json()
    assert before["capacity"] == 1000
    assert (await client.get("/health")).is_success
    assert (await client.get("/api/runtime-logs")).json()["cursor"] == before["cursor"]
    page = await client.get("/runtime-logs", headers={"Accept": "text/html"})
    assert page.status_code == 200 and 'id="app"' in page.text
