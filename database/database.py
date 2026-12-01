"""
TerraFetch – Async database engine, session factory, and initialisation.
"""
from __future__ import annotations

from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import AsyncGenerator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy import select, text

import config
from database.models import Base, Plan, Admin, AdminRole, Setting
from utils.logger import get_logger

log = get_logger(__name__)

# Create engine once at module level
engine = create_async_engine(
    config.DATABASE_URL,
    echo=False,
    future=True,
    # For SQLite: prevent "database is locked" on concurrent writes
    connect_args={"check_same_thread": False} if "sqlite" in config.DATABASE_URL else {},
)

AsyncSessionLocal = async_sessionmaker(
    bind=engine,
    class_=AsyncSession,
    expire_on_commit=False,
    autoflush=False,
)


@asynccontextmanager
async def get_session() -> AsyncGenerator[AsyncSession, None]:
    """Context manager that yields an async DB session and handles commit/rollback."""
    async with AsyncSessionLocal() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


async def init_db() -> None:
    """Create all tables and seed default data."""
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    log.info("Database tables created / verified.")
    await _seed_defaults()


async def _seed_defaults() -> None:
    """Insert default plans and owner admins if they don't already exist."""
    async with get_session() as session:
        # Seed default plans
        result = await session.execute(select(Plan))
        existing_plans = result.scalars().all()
        if not existing_plans:
            plans = [
                Plan(
                    name="Daily Plan",
                    price=config.DEFAULT_DAILY_PLAN_PRICE,
                    duration_days=1,
                    is_active=True,
                    description="1 day unlimited downloads",
                ),
                Plan(
                    name="Monthly Plan",
                    price=config.DEFAULT_MONTHLY_PLAN_PRICE,
                    duration_days=30,
                    is_active=True,
                    description="30 days unlimited downloads",
                ),
            ]
            session.add_all(plans)
            log.info("Default plans seeded.")

        # Seed owner admins from env
        for owner_id in config.OWNER_TELEGRAM_IDS:
            result = await session.execute(
                select(Admin).where(Admin.telegram_id == owner_id)
            )
            existing = result.scalar_one_or_none()
            if not existing:
                session.add(
                    Admin(
                        telegram_id=owner_id,
                        role=AdminRole.owner,
                        is_active=True,
                        added_by=owner_id,
                    )
                )
                log.info(f"Owner admin seeded: {owner_id}")

        # Seed default settings
        defaults = {
            "renewal_mode": "after_expiry",        # "immediately" or "after_expiry"
            "maintenance_mode": "false",
            "max_download_size": str(config.MAX_DOWNLOAD_SIZE),
        }
        for key, value in defaults.items():
            result = await session.execute(
                select(Setting).where(Setting.setting_key == key)
            )
            if not result.scalar_one_or_none():
                session.add(Setting(setting_key=key, setting_value=value))


async def get_setting(key: str, default: str = "") -> str:
    async with get_session() as session:
        result = await session.execute(
            select(Setting).where(Setting.setting_key == key)
        )
        row = result.scalar_one_or_none()
        return row.setting_value if row else default


async def set_setting(key: str, value: str) -> None:
    async with get_session() as session:
        result = await session.execute(
            select(Setting).where(Setting.setting_key == key)
        )
        row = result.scalar_one_or_none()
        if row:
            row.setting_value = value
        else:
            session.add(Setting(setting_key=key, setting_value=value))
