"""Job handlerlari uchun user_id -> UserContext."""

from __future__ import annotations

from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.context import UserContext
from app.core.errors import DatabaseError
from app.core.models import User


async def load_user_context(session: AsyncSession, user_id: int) -> UserContext:
    user = await session.get(User, user_id)
    if user is None:
        raise DatabaseError("user topilmadi")
    return UserContext(
        user_id=user.id,
        telegram_user_id=user.telegram_user_id,
        tz=ZoneInfo(user.tz),
        locale=user.locale,
    )
