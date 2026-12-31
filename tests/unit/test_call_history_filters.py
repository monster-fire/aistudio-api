"""Call history uses one filtered set for summary and pages, and one clock per row."""

import json
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path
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
    zone = timezone(timedelta(hours=8))
    today = datetime.now(zone).replace(hour=0, minute=0, second=0, microsecond=0)
    stamps = [
        (today - timedelta(milliseconds=1)).isoformat(),
        today.isoformat(),
        (today + timedelta(minutes=15)).isoformat(),
        (today + timedelta(minutes=30)).isoformat(),
        "not-a-timestamp",
    ]
    for i, stamp in enumerate(stamps):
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
        history.record(
            endpoint=endpoint, model=model, account_id=account, duration_ms=90_000
        )
    url = "/api/call-records"
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        assert (await client.get(url)).status_code == 401
        client.headers["Authorization"] = "Bearer test-admin"
        for parameter in ("since", "until"):
            for invalid in ("bad", "2026-01-01T16:00:00"):
                assert (
                    await client.get(url, params={parameter: invalid})
                ).status_code == 400
        response = await client.get(
            url,
            params={
                "since": today.astimezone(UTC).isoformat(),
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
        model = body["model_summaries"]["demo"]
        assert model["requests"] == model["success"] == 2
        assert model["total_tokens"] == 30
        assert model["last_used"] == stamps[2]
        assert len(body["items"]) == 1
        assert body["items"][0]["timestamp"] == today.isoformat()
        assert (await client.get(url)).json()["total"] == 8


async def test_history_until_is_exclusive_and_respects_timezone(history, monkeypatch):
    monkeypatch.setattr(settings, "web_password", "test-admin")
    zone = timezone(timedelta(hours=8))
    end = datetime.now(zone).replace(
        hour=0, minute=0, second=0, microsecond=0
    ) + timedelta(days=1)
    start = end - timedelta(days=1)
    stamps = [
        start.isoformat(),
        (end - timedelta(milliseconds=1)).isoformat(),
        end.isoformat(),
        (end + timedelta(milliseconds=1)).isoformat(),
    ]
    for stamp in stamps:
        history.record(endpoint="generateContent", model="demo").timestamp = stamp

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        client.headers["Authorization"] = "Bearer test-admin"
        response = await client.get(
            "/api/call-records",
            params={
                "since": start.astimezone(UTC).isoformat(),
                "until": end.astimezone(UTC).isoformat(),
            },
        )

    assert response.status_code == 200
    body = response.json()
    assert body["total"] == 2
    assert [item["timestamp"] for item in body["items"]] == stamps[1::-1]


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


def test_call_history_retention_uses_six_calendar_months():
    cutoff = call_history._retention_cutoff(datetime(2026, 8, 31, 12, 30, tzinfo=UTC))
    assert cutoff == datetime(2026, 2, 28, 12, 30, tzinfo=UTC)
    exact = CallRecord.from_dict({"id": "exact", "timestamp": cutoff.isoformat()})
    old = CallRecord.from_dict(
        {"id": "old", "timestamp": (cutoff - timedelta(microseconds=1)).isoformat()}
    )
    assert not exact.expired_before(cutoff)
    assert old.expired_before(cutoff)


def test_loading_call_history_prunes_old_records_and_compacts_file(
    tmp_path: Path, monkeypatch
):
    path = tmp_path / "call-history.jsonl"
    cutoff = call_history._retention_cutoff()
    rows = [
        CallRecord.from_dict(
            {"id": "expired", "timestamp": (cutoff - timedelta(days=1)).isoformat()}
        ),
        CallRecord.from_dict(
            {"id": "recent", "timestamp": (cutoff + timedelta(days=1)).isoformat()}
        ),
    ]
    path.write_text(
        "".join(json.dumps(row.to_dict()) + "\n" for row in rows), encoding="utf-8"
    )
    monkeypatch.setattr(settings, "persist_stats", True)
    monkeypatch.setattr(call_history, "resolve_call_history_file", lambda: path)

    store = CallHistoryStore()

    assert [row.id for row in store._records] == ["recent"]
    persisted = [
        json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
    ]
    assert [row["id"] for row in persisted] == ["recent"]


def test_retry_includes_other_rows_of_same_generation_before_scope_filters(history):
    first = history.record(
        endpoint="demo", model="demo", account_id="old", status="error", http_status=503
    )
    first.attempt_details = [AttemptDetail(1, 100, "503 UNAVAILABLE")]
    second = history.record(endpoint="demo", model="demo", account_id="new")
    second.request_id = first.request_id
    second.attempt_details = [*first.attempt_details, AttemptDetail(2, 300)]
    now = datetime.now(UTC)
    first.timestamp = (now - timedelta(seconds=2)).isoformat()
    second.timestamp = (now - timedelta(seconds=1)).isoformat()
    only = history.record(
        endpoint="demo", model="demo", account_id="old", status="error", http_status=503
    )
    only.timestamp = now.isoformat()
    only.attempt_details = list(first.attempt_details)
    assert history.query(status="retried")["total"] == 2
    assert history.query(status="retried", account_id="old")["total"] == 1
    assert (
        history.query(status="retried", since=now - timedelta(milliseconds=1500))[
            "total"
        ]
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
