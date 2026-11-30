from __future__ import annotations

from aiohttp.test_utils import TestClient, TestServer
from app.core.health import HealthService, db_check
from sqlalchemy.ext.asyncio import AsyncEngine


async def test_health_ok_and_fail(engine: AsyncEngine) -> None:
    svc = HealthService()
    svc.register("db", db_check(engine))
    async with TestClient(TestServer(svc.make_app())) as client:
        resp = await client.get("/health")
        assert resp.status == 200
        assert (await resp.json())["checks"] == {"db": True}

        async def bad() -> bool:
            raise RuntimeError("x")

        svc.register("bad", bad)
        resp = await client.get("/health")
        assert resp.status == 503
        assert (await resp.json())["checks"]["bad"] is False
