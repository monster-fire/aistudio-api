"""Health check, runtime stats, and call-record query routes."""

from __future__ import annotations

import time

from fastapi import APIRouter, Query, Response
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from aistudio_api.api.replay import replay_store
from aistudio_api.api.response_models import (
    AccountBreakdownItem,
    HealthResponse,
    ModelStatsResponse,
    StatsResponse,
    StatsTotalsResponse,
)
from aistudio_api.application.request_activity import (
    activity_snapshot,
    clear_recent_activity,
)
from aistudio_api.infrastructure.utils.runtime_logs import runtime_logs

public_router = APIRouter()
protected_router = APIRouter()


class ReplaySettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    enabled: bool | None = None
    keep_receiving: bool | None = None
    max_detached: int | None = Field(default=None, ge=1, le=16)


def health_response() -> HealthResponse:
    return HealthResponse(status="ok")


def stats_response() -> StatsResponse:
    from aistudio_api.api.state import runtime_state
    from aistudio_api.application.account_rotator import AccountRotator
    from aistudio_api.application.rotator_stats import get_pacific_date_key

    stats = dict(runtime_state.model_stats)
    rotator = runtime_state.rotator
    account_svc = runtime_state.account_service
    accounts_list = account_svc.list_accounts() if account_svc else []

    totals = StatsTotalsResponse(
        requests=sum(s.requests for s in stats.values()),
        success=sum(s.success for s in stats.values()),
        rate_limited=sum(s.rate_limited for s in stats.values()),
        errors=sum(s.errors for s in stats.values()),
        prompt_tokens=sum(s.prompt_tokens for s in stats.values()),
        completion_tokens=sum(s.completion_tokens for s in stats.values()),
        reasoning_tokens=sum(s.reasoning_tokens for s in stats.values()),
        cached_tokens=sum(s.cached_tokens for s in stats.values()),
        total_tokens=sum(s.total_tokens for s in stats.values()),
    )

    models = {}
    now = time.time()
    current_la = get_pacific_date_key(now)
    for name, s in stats.items():
        clean_m = name.removeprefix("models/").lower()
        breakdown: list[AccountBreakdownItem] = []

        if rotator:
            for acc in accounts_list:
                st = rotator.get_account_stats(acc.id)
                if not st:
                    continue
                st._check_date_reset(current_la)
                if clean_m not in st.daily_models:
                    continue
                m_daily = st.daily_models[clean_m]
                metrics = AccountRotator.build_model_quota_metrics(
                    acc.tier, clean_m, m_daily, now=now
                )
                cd_rem = int(str(metrics["cooldown_remaining"]))
                raw_cd_until = metrics["cooldown_until"]
                raw_tok_quota = metrics["configured_token_quota"]
                breakdown.append(
                    AccountBreakdownItem(
                        account_id=acc.id,
                        name=acc.name,
                        auth_user=acc.auth_user,
                        email=acc.email,
                        tier=acc.tier,
                        group=acc.group,
                        enabled=acc.enabled,
                        today_requests=m_daily.requests,
                        today_success=m_daily.success,
                        today_rate_limited=m_daily.rate_limited,
                        today_tokens=m_daily.total_tokens,
                        today_reasoning_tokens=m_daily.reasoning_tokens,
                        configured_quota=int(str(metrics["configured_quota"])),
                        configured_token_quota=int(str(raw_tok_quota))
                        if raw_tok_quota is not None
                        else None,
                        quota_used_percent=float(str(metrics["quota_used_percent"])),
                        token_quota_used_percent=float(
                            str(metrics["token_quota_used_percent"])
                        ),
                        is_available=acc.enabled
                        and cd_rem == 0
                        and not st.session_expired,
                        cooldown_remaining=cd_rem,
                        cooldown_until=str(raw_cd_until)
                        if raw_cd_until is not None
                        else None,
                        last_limit_unit=m_daily.last_limit_unit,
                        last_limit_dimension=m_daily.last_limit_dimension,
                        last_limit_value=m_daily.last_limit_value,
                        last_limit_reason=m_daily.last_limit_reason,
                    )
                )

        models[name] = ModelStatsResponse(
            requests=s.requests,
            success=s.success,
            rate_limited=s.rate_limited,
            errors=s.errors,
            prompt_tokens=s.prompt_tokens,
            completion_tokens=s.completion_tokens,
            reasoning_tokens=s.reasoning_tokens,
            cached_tokens=s.cached_tokens,
            total_tokens=s.total_tokens,
            finish_reasons=dict(s.finish_reasons),
            last_used=s.last_used,
            account_breakdown=breakdown,
        )
    return StatsResponse(models=models, totals=totals)


@public_router.get("/health", response_model=HealthResponse)
async def health():
    return health_response()


@protected_router.get("/stats", response_model=StatsResponse)
async def stats():
    return stats_response()


@protected_router.get("/api/call-activity")
async def list_call_activity() -> dict[str, object]:
    return {**activity_snapshot(), "replay": replay_store.snapshot()}


@protected_router.get("/api/runtime-logs")
async def list_runtime_logs(
    response: Response,
    after: int = Query(default=0, ge=0),
    stream_id: str | None = Query(default=None, max_length=64),
) -> dict[str, object]:
    response.headers["Cache-Control"] = "no-store"
    return runtime_logs.snapshot(after, stream_id)


@protected_router.patch("/api/replay")
async def configure_replay(req: ReplaySettingsPatch) -> dict[str, object]:
    """Apply replay limits to this process only."""
    await replay_store.configure(
        enabled=req.enabled,
        keep_receiving=req.keep_receiving,
        max_detached=req.max_detached,
    )
    return replay_store.snapshot()


@protected_router.delete("/api/replay")
async def clear_replay() -> dict[str, int]:
    return {"cleared": await replay_store.clear()}


@protected_router.delete("/api/call-activity/{activity_id}")
async def cancel_background_generation(activity_id: str) -> dict[str, bool]:
    """Cancel only a disconnected replay producer, never an attached request."""
    return {"cancelled": await replay_store.cancel_detached(activity_id)}


@protected_router.get("/api/call-records")
async def list_call_records(
    limit: int = 50,
    offset: int = 0,
    status: str | None = None,
    model: str | None = None,
    account_id: str | None = None,
    search: str | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
) -> dict[str, object]:
    """按状态、模型、账号、关键字和带时区的时间范围筛选调用记录。"""
    from aistudio_api.application.call_history import call_history_store

    return call_history_store.query(
        limit=limit,
        offset=offset,
        status=status,
        model=model,
        account_id=account_id,
        search=search,
        since=since,
        until=until,
    )


@protected_router.delete("/api/call-records")
async def clear_call_records() -> dict[str, object]:
    """清空所有已记录的 API 调用历史。"""
    from aistudio_api.application.call_history import call_history_store

    cleared = call_history_store.clear(persist=True)
    clear_recent_activity()
    return {"ok": True, "cleared": cleared}
