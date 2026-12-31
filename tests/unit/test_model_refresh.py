"""模型目录过期、刷新失败与失效时的并发行为。"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from aistudio_api.infrastructure.gateway import model_discovery
from aistudio_api.infrastructure.gateway.model_discovery import ModelDiscoveryService


@pytest.fixture
def catalog(monkeypatch):
    store = MagicMock()
    store.get_active_account.return_value = None
    store.list_accounts.return_value = [
        SimpleNamespace(id="test", enabled=True, auth_user="0", tier="Free")
    ]
    monkeypatch.setattr(
        "aistudio_api.infrastructure.account.account_store.AccountStore", lambda: store
    )
    monkeypatch.setattr(
        model_discovery, "load_cookies_from_auth_file", lambda _: {"mock": "shared"}
    )
    now = MagicMock(return_value=1000.0)
    monkeypatch.setattr(
        model_discovery, "time", SimpleNamespace(time=now, monotonic=now)
    )
    service = ModelDiscoveryService()
    fetch = AsyncMock(return_value=[{"id": "old", "aliases": ["alias"]}])
    monkeypatch.setattr(service, "_fetch_via_http", fetch)
    monkeypatch.setattr(service, "_fetch_quota_models_via_http", AsyncMock())
    return service, fetch, now


async def test_stale_list_and_details_share_one_background_refresh(catalog):
    service, fetch, clock = catalog
    old = await service.get_models()
    started, release = asyncio.Event(), asyncio.Event()

    async def slow_fetch(*args, **kwargs):
        started.set()
        await release.wait()
        return [{"id": "new"}]

    fetch.side_effect = slow_fetch
    clock.return_value += 601
    try:
        async with asyncio.timeout(1):
            assert await service.get_models() == old
            await started.wait()
            assert await service.get_model_by_id("alias") == old[0]
            assert all(
                result == old
                for result in await asyncio.gather(
                    *(service.get_models() for _ in range(8))
                )
            )
        # 强制刷新应等到本次刷新完成，并复用同一份结果。
        forced = asyncio.create_task(service.get_models(force_refresh=True))
        await asyncio.sleep(0)
        assert not forced.done()
        release.set()
        assert await forced == [{"id": "new"}]
        assert service.get_cached_model_info("alias") is None
        assert await service.get_models() == [{"id": "new"}]
        assert fetch.await_count == 2
    finally:
        release.set()
        await service.close()


async def test_failed_refresh_preserves_real_catalog_and_cools_down(catalog):
    service, fetch, clock = catalog
    old = await service.get_models()
    clock.return_value += 601
    fetch.side_effect = OSError("offline")
    assert await service.get_models() == old
    await service._refresh_task
    assert await service.get_models() == old
    assert service.get_cached_model_info("alias") == old[0]
    await asyncio.sleep(0)
    assert fetch.await_count == 2
    clock.return_value += 31
    fetch.side_effect = None
    fetch.return_value = [{"id": "new"}]
    assert await service.get_models() == old
    await service._refresh_task
    assert await service.get_models() == [{"id": "new"}]
    assert fetch.await_count == 3


async def test_fallback_single_flight_and_force_refresh_bypasses_cooldown(catalog):
    service, fetch, _ = catalog
    fetch.return_value = []
    catalogs = await asyncio.gather(*(service.get_models() for _ in range(8)))
    assert catalogs[0] and all(result == catalogs[0] for result in catalogs)
    assert fetch.await_count == 1
    fetch.return_value = [{"id": "new"}]
    assert await service.get_models(force_refresh=True) == [{"id": "new"}]
    assert fetch.await_count == 2


@pytest.mark.parametrize("shutdown", [False, True])
async def test_invalidation_and_close_discard_inflight_refresh(catalog, shutdown):
    service, fetch, clock = catalog
    old = await service.get_models()
    started, stopped = asyncio.Event(), asyncio.Event()

    async def blocked(*args, **kwargs):
        try:
            started.set()
            await asyncio.Event().wait()
        finally:
            await asyncio.sleep(0)
            stopped.set()

    clock.return_value += 601
    fetch.side_effect = blocked
    async with asyncio.timeout(1):
        assert await service.get_models() == old
        await started.wait()
        if shutdown:
            await service.close()
            assert stopped.is_set()
        else:
            service.invalidate_cache()
            assert service.get_cached_model_info("alias") is None
            fetch.side_effect = None
            fetch.return_value = [{"id": "after-change"}]
            assert await service.get_models() == [{"id": "after-change"}]
            await stopped.wait()
            assert await service.get_models() == [{"id": "after-change"}]


async def test_explicit_lookup_never_reads_or_updates_shared_catalog(catalog):
    service, fetch, _ = catalog
    old = await service.get_models()
    fetch.return_value = [{"id": "private"}]
    assert await service.get_models(cookies={"mock": "private"}) == [{"id": "private"}]
    assert await service.get_models() == old
    assert service.get_cached_model_info("private") is None
    fetch.return_value = []
    assert old[0] not in await service.get_models(cookies={"mock": "private"})
    assert await service.get_models() == old


async def test_invalidation_rejects_a_late_foreground_result(catalog):
    service, fetch, _ = catalog
    started, release = asyncio.Event(), asyncio.Event()

    async def delayed(*args, **kwargs):
        started.set()
        await release.wait()
        return [{"id": "obsolete"}]

    fetch.side_effect = delayed
    pending = asyncio.create_task(service.get_models())
    async with asyncio.timeout(1):
        await started.wait()
        service.invalidate_cache()
        release.set()
        assert {"id": "obsolete"} not in await pending
        assert service.get_cached_model_info("obsolete") is None
        fetch.side_effect = None
        fetch.return_value = [{"id": "current"}]
        assert await service.get_models() == [{"id": "current"}]
