"""
TerraFetch – User service: create, fetch, ban, update users.
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import select, update

from database.database import get_session
from database.models import User
from utils.logger import get_logger

log = get_logger(__name__)


async def get_or_create_user(
    telegram_id: int,
    username: str | None = None,
    first_name: str | None = None,
    last_name: str | None = None,
) -> User:
    async with get_session() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        user = result.scalar_one_or_none()
        if user is None:
            user = User(
                telegram_id=telegram_id,
                username=username,
                first_name=first_name,
                last_name=last_name,
            )
            session.add(user)
            await session.flush()
            log.info(f"New user registered: {telegram_id} (@{username})")
        else:
            # Update profile fields
            changed = False
            if username and user.username != username:
                user.username = username
                changed = True
            if first_name and user.first_name != first_name:
                user.first_name = first_name
                changed = True
            if last_name and user.last_name != last_name:
                user.last_name = last_name
                changed = True
            user.last_active = datetime.now(timezone.utc)
        return user


async def get_user(telegram_id: int) -> User | None:
    async with get_session() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()


async def is_user_banned(telegram_id: int) -> bool:
    async with get_session() as session:
        result = await session.execute(
            select(User.is_banned).where(User.telegram_id == telegram_id)
        )
        row = result.scalar_one_or_none()
        return bool(row)


async def ban_user(telegram_id: int, reason: str = "") -> bool:
    async with get_session() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        user = result.scalar_one_or_none()
        if not user:
            return False
        user.is_banned = True
        user.ban_reason = reason
        return True


async def unban_user(telegram_id: int) -> bool:
    async with get_session() as session:
        result = await session.execute(
            select(User).where(User.telegram_id == telegram_id)
        )
        user = result.scalar_one_or_none()
        if not user:
            return False
        user.is_banned = False
        user.ban_reason = None
        return True


async def get_all_users(limit: int = 50, offset: int = 0) -> list[User]:
    async with get_session() as session:
        result = await session.execute(
            select(User).order_by(User.created_at.desc()).limit(limit).offset(offset)
        )
        return list(result.scalars().all())


async def search_users(query: str) -> list[User]:
    """Search by Telegram ID (numeric) or username."""
    async with get_session() as session:
        if query.lstrip("-").isdigit():
            result = await session.execute(
                select(User).where(User.telegram_id == int(query))
            )
        else:
            q = f"%{query.lstrip('@')}%"
            result = await session.execute(
                select(User).where(User.username.ilike(q))
            )
        return list(result.scalars().all())


async def count_users() -> int:
    from sqlalchemy import func
    async with get_session() as session:
        result = await session.execute(select(func.count()).select_from(User))
        return result.scalar_one()
