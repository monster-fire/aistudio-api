"""Call history uses one filtered set for summary and pages, and one clock per row."""

from datetime import UTC, datetime
from unittest.mock import MagicMock

import httpx
import pytest

from aistudio_api.api.app import app
from aistudio_api.application import call_history, request_activity
from aistudio_api.application.call_history import CallHistoryStore, CallRecord
from aistudio_api.application.request_activity import AttemptDetail, GenerationActivity
from aistudio_api.config import settings


@pytest.fixture
def history(monkeypatch):
    monkeypatch.setattr(settings, "persist_stats", False)
    store = CallHistoryStore()
    monkeypatch.setattr(call_history, "call_history_store", store)
    return store


async def test_history_filters_before_summary_and_pagination(history, monkeypatch):
    monkeypatch.setattr(settings, "web_password", "test-admin")
    for i, stamp in enumerate(
        [
            "2026-01-01T23:59:59.999+08:00",
            "2026-01-02T00:00:00+08:00",
            "2026-01-01T16:15:00Z",
            "2026-01-01T16:30:00Z",
            "not-a-timestamp",
        ]
    ):
        record = history.record(
            endpoint="generateContent",
            model="demo",
            account_id="sample",
            account_name="Test account",
            duration_ms=59_999.9 if i == 3 else 60_000,
            usage={"total_tokens": i * 10},
        )
        record.timestamp = stamp
    for endpoint, model, account in [
        ("other", "demo", "sample"),
        ("generateContent", "another", "sample"),
        ("generateContent", "demo", "else"),
    ]:
        row = history.record(
            endpoint=endpoint, model=model, account_id=account, duration_ms=90_000
        )
        row.timestamp = "2026-01-01T16:00:00Z"
    url = "/api/call-records"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get(url)).status_code == 401
        client.headers["Authorization"] = "Bearer test-admin"
        for invalid in ("bad", "2026-01-01T16:00:00"):
            assert (await client.get(url, params={"since": invalid})).status_code == 400
        response = await client.get(
            url,
            params={
                "since": "2026-01-01T16:00:00.000Z",
                "status": "slow",
                "model": "models/demo",
                "account_id": "sample",
                "search": "generatecontent",
                "offset": 1,
                "limit": 1,
            },
        )
        assert response.status_code == 200
        body = response.json()
        assert body["total"] == body["summary"]["total"] == 2
        assert body["summary"]["success"] == 2
        assert body["summary"]["total_tokens"] == 30
        assert body["summary"]["avg_duration_ms"] == 60_000
        assert len(body["items"]) == 1
        assert body["items"][0]["timestamp"] == "2026-01-02T00:00:00+08:00"
        assert (await client.get(url)).json()["total"] == 8


def test_timeout_is_current_result_not_any_prior_attempt(history):
    for status in (408, 504):
        history.record(
            endpoint="demo", model="demo", status="error", http_status=status
        )
    wrapped = history.record(
        endpoint="demo", model="demo", status="error", http_status=502
    )
    wrapped.attempt_details = [AttemptDetail(1, 100, "504 DEADLINE_EXCEEDED")]
    history.record(
        endpoint="demo",
        model="demo",
        status="error",
        http_status=502,
        error_message="PoolTimeout",
    )
    later = history.record(endpoint="demo", model="demo")
    later.attempt_details = [
        AttemptDetail(1, 100, "504 DEADLINE_EXCEEDED"),
        AttemptDetail(2, 50),
    ]
    assert history.query(status="timeout")["total"] == 3
    assert history.query(status="error")["total"] == 4
    assert history.query(status="retried")["total"] == 1


def test_retry_includes_other_rows_of_same_generation_before_scope_filters(history):
    first = history.record(
        endpoint="demo", model="demo", account_id="old", status="error", http_status=503
    )
    first.attempt_details = [AttemptDetail(1, 100, "503 UNAVAILABLE")]
    second = history.record(endpoint="demo", model="demo", account_id="new")
    second.request_id = first.request_id
    second.attempt_details = [*first.attempt_details, AttemptDetail(2, 300)]
    first.timestamp = "2026-01-01T00:00:00+00:00"
    second.timestamp = "2026-01-01T00:00:02+00:00"
    only = history.record(
        endpoint="demo", model="demo", account_id="old", status="error", http_status=503
    )
    only.attempt_details = list(first.attempt_details)
    assert history.query(status="retried")["total"] == 2
    assert history.query(status="retried", account_id="old")["total"] == 1
    assert (
        history.query(
            status="retried", since=datetime(2026, 1, 1, 0, 0, 1, tzinfo=UTC)
        )["total"]
        == 1
    )


def test_successful_stream_timings_include_retry_in_preparation(history, monkeypatch):
    clock = MagicMock(return_value=0.0)
    monkeypatch.setattr(request_activity, "time", MagicMock(monotonic=clock))
    run = GenerationActivity("demo", True, started=0.0)
    try:
        with run.observe():
            run.preparing()
            clock.return_value = 1
            run.end_attempt()
            run.preparing()
            clock.return_value = 1.05
            run.sent()
            clock.return_value = 2
            run.received("thinking")
            clock.return_value = 3
            run.received("body")
            clock.return_value = 4
            run.completed("STOP", None)
            row = history.record(
                endpoint="streamGenerateContent",
                model="demo",
                stream=True,
                duration_ms=4_000,
                ttft_ms=2_000,
            )
    finally:
        run.finish("success")
    assert (row.preparation_ms, row.wait_ms, row.thinking_ms, row.output_ms) == (
        1_050,
        950,
        1_000,
        1_000,
    )
    assert CallRecord.from_dict(row.to_dict()) == row


@pytest.mark.parametrize("stream", [True, False])
def test_per_attempt_timings_ignore_previous_attempts(history, monkeypatch, stream):
    clock = MagicMock(return_value=0.0)
    monkeypatch.setattr(request_activity, "time", MagicMock(monotonic=clock))
    run = GenerationActivity("demo", stream, started=0.0)
    try:
        with run.observe():
            run.preparing()
            clock.return_value = 7
            run.preparing()
            clock.return_value = 7.05
            run.sent()
            clock.return_value = 10
            row = history.record(
                endpoint="demo",
                model="demo",
                duration_ms=3_000,
                stream=stream,
                status="error" if stream else "success",
                http_status=504 if stream else 200,
            )
    finally:
        run.finish("aborted")
    assert (row.preparation_ms, row.wait_ms) == (50, 2950)
    assert row.thinking_ms is None and row.output_ms is None


@pytest.mark.parametrize(
    ("first_kind", "thinking", "output"), [("thinking", 500, None), ("body", None, 500)]
)
def test_interrupted_stream_counts_only_observed_phases(
    history, monkeypatch, first_kind, thinking, output
):
    clock = MagicMock(return_value=0.0)
    monkeypatch.setattr(request_activity, "time", MagicMock(monotonic=clock))
    run = GenerationActivity("demo", True, started=0.0)
    try:
        with run.observe():
            run.preparing()
            clock.return_value = 5
            run.preparing()
            clock.return_value = 5.1
            run.sent()
            clock.return_value = 5.5
            run.received(first_kind)
            clock.return_value = 6
            row = history.record(
                endpoint="streamGenerateContent",
                model="demo",
                duration_ms=1000,
                stream=True,
                status="error",
                http_status=502,
            )
    finally:
        run.finish("error")
    assert (row.preparation_ms, row.wait_ms) == (100, 400)
    assert (row.thinking_ms, row.output_ms) == (thinking, output)


def test_old_and_unmonitored_rows_have_no_inferred_timings(history):
    raw = {"id": "test", "duration_ms": 1000.0, "ttft_ms": 300.0}
    for row in (
        CallRecord.from_dict(raw),
        history.record(endpoint="demo", model="demo", duration_ms=1000, ttft_ms=300),
    ):
        assert row.preparation_ms is None and row.wait_ms is None
        assert row.thinking_ms is None and row.output_ms is None
