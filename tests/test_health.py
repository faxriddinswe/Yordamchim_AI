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


async def test_health_server_real_http_200_and_503() -> None:
    from aiohttp import ClientSession
    from app.core.health import start_health_server

    svc = HealthService()

    async def good() -> bool:
        return True

    svc.register("db", good)
    runner = await start_health_server(svc, "127.0.0.1", 0)
    try:
        port = runner.addresses[0][1]
        async with ClientSession() as http:
            async with http.get(f"http://127.0.0.1:{port}/health") as r:
                assert r.status == 200
                assert (await r.json())["status"] == "ok"

            async def bad() -> bool:
                return False

            svc.register("llm", bad)
            async with http.get(f"http://127.0.0.1:{port}/health") as r:
                assert r.status == 503
                body = await r.json()
                assert body == {"status": "fail", "checks": {"db": True, "llm": False}}
    finally:
        await runner.cleanup()
