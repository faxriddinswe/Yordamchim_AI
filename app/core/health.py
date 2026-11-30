"""/health HTTP serveri (127.0.0.1). Tekshiruvlar ro'yxatdan o'tkaziladi (DB ping, ...)."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable

from aiohttp import web
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

log = logging.getLogger(__name__)

HealthCheck = Callable[[], Awaitable[bool]]


class HealthService:
    def __init__(self) -> None:
        self._checks: dict[str, HealthCheck] = {}

    def register(self, name: str, check: HealthCheck) -> None:
        self._checks[name] = check

    async def run(self) -> tuple[bool, dict[str, bool]]:
        results: dict[str, bool] = {}
        for name, check in self._checks.items():
            try:
                results[name] = await check()
            except Exception:
                log.warning("health_check_failed", extra={"event": "health.fail", "check": name})
                results[name] = False
        return all(results.values()), results

    def make_app(self) -> web.Application:
        async def handler(_request: web.Request) -> web.Response:
            ok, results = await self.run()
            return web.json_response(
                {"status": "ok" if ok else "fail", "checks": results}, status=200 if ok else 503
            )

        app = web.Application()
        app.router.add_get("/health", handler)
        return app


def db_check(engine: AsyncEngine) -> HealthCheck:
    async def check() -> bool:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True

    return check


async def start_health_server(service: HealthService, host: str, port: int) -> web.AppRunner:
    runner = web.AppRunner(service.make_app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    return runner
