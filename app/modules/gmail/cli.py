"""Egasi uchun CLI: `python -m app.modules.gmail.cli auth|status|disconnect`.

`auth`: to'liq loopback oqimi (Google hujjati: desktop ilovalar uchun tavsiya etilgan). Brauzer
ochiladigan mashinada ishga tushiring (`.env`: DATABASE_URL, APP_ENCRYPTION_KEY, GMAIL_*).
Serverda bo'lsa: `ssh -L PORT:127.0.0.1:PORT server` va `--port PORT`. Yoki Telegramda
`/gmail connect` (havola + manzilni yuborish) - docs/GMAIL_SETUP.md.
Token ekranga/logga chiqarilmaydi: to'g'ridan-to'g'ri shifrlangan holda DBga yoziladi.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import webbrowser
from zoneinfo import ZoneInfo

from app.core.clock import SystemClock
from app.core.config import load_settings
from app.core.context import UserContext
from app.core.db import UnitOfWork, create_engine, create_session_factory
from app.core.errors import AppError
from app.core.repositories import UserRepository
from app.modules.gmail.config import load_gmail_settings
from app.modules.gmail.service import GmailService
from app.modules.gmail.wiring import build_gmail_service

SUCCESS_PAGE = (
    b"HTTP/1.1 200 OK\r\nContent-Type: text/plain; charset=utf-8\r\nConnection: close\r\n\r\n"
    b"Ruxsat olindi. Bu oynani yopishingiz mumkin."
)


async def wait_for_redirect(port: int) -> tuple[asyncio.Server, asyncio.Future[str]]:
    fut: asyncio.Future[str] = asyncio.get_running_loop().create_future()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            line = (await asyncio.wait_for(reader.readline(), 5)).decode("latin-1")
            parts = line.split(" ")
            if len(parts) >= 2 and parts[0] == "GET" and not fut.done():
                fut.set_result(parts[1])
            writer.write(SUCCESS_PAGE)
            await writer.drain()
        except (TimeoutError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(handle, "127.0.0.1", port)
    return server, fut


async def _service() -> tuple[GmailService, UserContext, object]:
    settings = load_settings()
    gs = load_gmail_settings()
    engine = create_engine(settings.database_url)
    factory = create_session_factory(engine)
    async with UnitOfWork(factory) as uow:
        user = await UserRepository(uow.session, SystemClock()).ensure(
            settings.owner_telegram_id, tz=settings.default_tz, locale=settings.default_locale
        )
    ctx = UserContext(user.id, user.telegram_user_id, ZoneInfo(user.tz), user.locale)
    svc = build_gmail_service(
        settings, gs, factory, SystemClock(), llm=None, notifier=None, alerts=None
    )
    return svc, ctx, engine


async def cmd_auth(port: int, open_browser: bool) -> int:
    svc, ctx, engine = await _service()
    try:
        server, fut = await wait_for_redirect(port)
        real_port = server.sockets[0].getsockname()[1]
        redirect = f"http://127.0.0.1:{real_port}"
        start = await svc.begin_connect(ctx, redirect_uri=redirect)
        print("Brauzerda oching va faqat 'gmail.readonly' ruxsatini bering:\n" + start.url)
        if open_browser:
            webbrowser.open(start.url)
        try:
            path = await asyncio.wait_for(fut, 300)
        finally:
            server.close()
        status = await svc.finish_connect(ctx, redirect + path)
        print(status.text)
        return 0
    except (AppError, TimeoutError) as exc:
        print(f"Xato: {getattr(exc, 'code', type(exc).__name__)}", file=sys.stderr)
        return 1
    finally:
        await svc.close()
        await engine.dispose()  # type: ignore[attr-defined]


async def cmd_status() -> int:
    svc, ctx, engine = await _service()
    try:
        print((await svc.status(ctx)).text)
        return 0
    finally:
        await svc.close()
        await engine.dispose()  # type: ignore[attr-defined]


async def cmd_disconnect() -> int:
    svc, ctx, engine = await _service()
    try:
        print("uzildi" if await svc.disconnect(ctx) else "ulanmagan edi")
        return 0
    finally:
        await svc.close()
        await engine.dispose()  # type: ignore[attr-defined]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="gmail-cli")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("auth", help="Gmail (read-only) ulash: loopback OAuth")
    a.add_argument("--port", type=int, default=0, help="loopback port (0 = tasodifiy)")
    a.add_argument("--no-browser", action="store_true")
    sub.add_parser("status")
    sub.add_parser("disconnect")
    args = p.parse_args(argv)
    if args.cmd == "auth":
        return asyncio.run(cmd_auth(args.port, not args.no_browser))
    if args.cmd == "status":
        return asyncio.run(cmd_status())
    return asyncio.run(cmd_disconnect())


if __name__ == "__main__":
    sys.exit(main())
