from __future__ import annotations

import asyncio
import os
import signal

import pytest
from app.main import ALLOWED_UPDATES, install_shutdown_signals


async def test_sigterm_cancels_task_and_finally_runs() -> None:
    cleaned: list[str] = []

    async def body() -> None:
        install_shutdown_signals(asyncio.current_task())  # type: ignore[arg-type]
        try:
            os.kill(os.getpid(), signal.SIGTERM)
            await asyncio.sleep(5)
        finally:
            cleaned.append("clean")  # scheduler.stop + heartbeat clean shu yerda

    with pytest.raises(asyncio.CancelledError):
        await asyncio.create_task(body())
    assert cleaned == ["clean"]


def test_allowed_updates_kept() -> None:
    assert ALLOWED_UPDATES == ["message", "callback_query"]
