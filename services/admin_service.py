"""
TerraFetch – Admin service: role checks, admin management, activity logging.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select

import config
from database.database import get_session
from database.models import Admin, AdminLog, AdminRole
from utils.logger import get_logger

log = get_logger(__name__)


async def is_admin(telegram_id: int) -> bool:
    """Return True if the user is an active admin or owner."""
    if telegram_id in config.OWNER_TELEGRAM_IDS:
        return True
    async with get_session() as session:
        result = await session.execute(
            select(Admin).where(
                Admin.telegram_id == telegram_id,
                Admin.is_active == True,
            )
        )
        return result.scalar_one_or_none() is not None


async def is_owner(telegram_id: int) -> bool:
    return telegram_id in config.OWNER_TELEGRAM_IDS


async def get_admin(telegram_id: int) -> Optional[Admin]:
    async with get_session() as session:
        result = await session.execute(
            select(Admin).where(Admin.telegram_id == telegram_id)
        )
        return result.scalar_one_or_none()


async def get_admin_role(telegram_id: int) -> str:
    if telegram_id in config.OWNER_TELEGRAM_IDS:
        return "owner"
    adm = await get_admin(telegram_id)
    if adm and adm.is_active:
        return adm.role.value
    return "none"


async def add_admin(
    telegram_id: int,
    role: str,
    added_by: int,
    username: str | None = None,
) -> tuple[bool, str]:
    if telegram_id in config.OWNER_TELEGRAM_IDS:
        return False, "This user is already a configured owner."

    existing = await get_admin(telegram_id)
    async with get_session() as session:
        if existing:
            result = await session.execute(select(Admin).where(Admin.telegram_id == telegram_id))
            adm = result.scalar_one()
            adm.is_active = True
            adm.role = AdminRole(role)
            await log_action(added_by, "admin_re_enabled", f"Re-enabled admin {telegram_id} as {role}")
            return True, f"Admin {telegram_id} re-enabled as {role}."
        else:
            adm = Admin(
                telegram_id=telegram_id,
                username=username,
                role=AdminRole(role),
                is_active=True,
                added_by=added_by,
            )
            session.add(adm)

    await log_action(added_by, "admin_added", f"Added {telegram_id} as {role}")
    return True, f"Admin {telegram_id} added as {role}."


async def remove_admin(telegram_id: int, removed_by: int) -> tuple[bool, str]:
    if telegram_id in config.OWNER_TELEGRAM_IDS:
        return False, "Cannot remove an owner configured in environment variables."

    async with get_session() as session:
        result = await session.execute(select(Admin).where(Admin.telegram_id == telegram_id))
        adm = result.scalar_one_or_none()
        if not adm:
            return False, "Admin not found."
        adm.is_active = False

    await log_action(removed_by, "admin_removed", f"Removed admin {telegram_id}")
    return True, f"Admin {telegram_id} removed."


async def list_admins() -> list[Admin]:
    async with get_session() as session:
        result = await session.execute(
            select(Admin).where(Admin.is_active == True).order_by(Admin.created_at)
        )
        return list(result.scalars().all())


async def log_action(
    admin_telegram_id: int,
    action: str,
    details: str = "",
    target_user_id: int | None = None,
) -> None:
    async with get_session() as session:
        entry = AdminLog(
            admin_telegram_id=admin_telegram_id,
            action=action,
            details=details,
            target_user_id=target_user_id,
        )
        session.add(entry)


async def get_recent_logs(limit: int = 30) -> list[AdminLog]:
    async with get_session() as session:
        result = await session.execute(
            select(AdminLog).order_by(AdminLog.created_at.desc()).limit(limit)
        )
        return list(result.scalars().all())


async def get_logs_by_admin(admin_telegram_id: int, limit: int = 20) -> list[AdminLog]:
    async with get_session() as session:
        result = await session.execute(
            select(AdminLog)
            .where(AdminLog.admin_telegram_id == admin_telegram_id)
            .order_by(AdminLog.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())
