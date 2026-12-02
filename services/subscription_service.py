"""
TerraFetch – Subscription service.
Handles access checks, activations, extensions, and renewals.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select, and_
from sqlalchemy.orm import selectinload

from database.database import get_session, get_setting
from database.models import Subscription, SubscriptionSource, SubscriptionStatus, Plan
from utils.logger import get_logger
from utils.dt import ensure_utc

log = get_logger(__name__)


async def has_active_subscription(telegram_user_id: int) -> bool:
    """Return True if the user currently has non-expired, non-revoked access."""
    sub = await get_active_subscription(telegram_user_id)
    return sub is not None


async def get_active_subscription(telegram_user_id: int) -> Optional[Subscription]:
    """Return the user's active subscription row, or None."""
    now = datetime.now(timezone.utc)
    async with get_session() as session:
        result = await session.execute(
            select(Subscription)
            .options(selectinload(Subscription.plan))
            .where(
                and_(
                    Subscription.telegram_user_id == telegram_user_id,
                    Subscription.status == SubscriptionStatus.active,
                    Subscription.expires_at > now,
                )
            )
            .order_by(Subscription.expires_at.desc())
        )
        return result.scalars().first()


async def activate_subscription(
    telegram_user_id: int,
    plan_id: int,
    source: SubscriptionSource,
    duration_days: int,
    duration_hours: int = 0,
) -> Subscription:
    """
    Activate (or extend) a subscription.
    If the user has an active sub and renewal_mode == 'after_expiry',
    the new period starts after the existing expiry.
    """
    renewal_mode = await get_setting("renewal_mode", "after_expiry")
    now = datetime.now(timezone.utc)
    duration = timedelta(days=duration_days, hours=duration_hours)

    existing = await get_active_subscription(telegram_user_id)
    if existing and renewal_mode == "after_expiry":
        # ensure_utc: SQLite may return naive datetime
        starts_at = ensure_utc(existing.expires_at) or now
    else:
        starts_at = now

    expires_at = starts_at + duration

    async with get_session() as session:
        sub = Subscription(
            telegram_user_id=telegram_user_id,
            plan_id=plan_id,
            source=source,
            starts_at=starts_at,
            expires_at=expires_at,
            status=SubscriptionStatus.active,
        )
        session.add(sub)
        await session.flush()
        log.info(
            f"Subscription activated for {telegram_user_id}: "
            f"{duration_days}d {duration_hours}h, expires {expires_at.isoformat()}"
        )
        return sub


async def extend_subscription(
    telegram_user_id: int,
    extra_days: int,
    admin_id: int,
) -> Subscription:
    """Add extra_days to the user's current expiry (or from now if no active sub)."""
    existing = await get_active_subscription(telegram_user_id)
    now = datetime.now(timezone.utc)
    # ensure_utc: SQLite may return naive datetime
    base = ensure_utc(existing.expires_at) if existing else now
    new_expiry = base + timedelta(days=extra_days)

    async with get_session() as session:
        if existing:
            result = await session.execute(
                select(Subscription).where(Subscription.id == existing.id)
            )
            sub = result.scalar_one()
            sub.expires_at = new_expiry
        else:
            sub = Subscription(
                telegram_user_id=telegram_user_id,
                plan_id=None,
                source=SubscriptionSource.manual,
                starts_at=now,
                expires_at=new_expiry,
                status=SubscriptionStatus.active,
            )
            session.add(sub)
        log.info(
            f"Admin {admin_id} extended sub for {telegram_user_id} "
            f"by {extra_days}d → {new_expiry.isoformat()}"
        )
        return sub


async def revoke_subscription(telegram_user_id: int, admin_id: int) -> bool:
    """Revoke all active subscriptions for a user."""
    async with get_session() as session:
        result = await session.execute(
            select(Subscription).where(
                and_(
                    Subscription.telegram_user_id == telegram_user_id,
                    Subscription.status == SubscriptionStatus.active,
                )
            )
        )
        subs = result.scalars().all()
        if not subs:
            return False
        for sub in subs:
            sub.status = SubscriptionStatus.revoked
        log.info(f"Admin {admin_id} revoked subscription for {telegram_user_id}")
        return True


async def get_subscription_history(telegram_user_id: int) -> list[Subscription]:
    async with get_session() as session:
        result = await session.execute(
            select(Subscription)
            .options(selectinload(Subscription.plan))
            .where(Subscription.telegram_user_id == telegram_user_id)
            .order_by(Subscription.created_at.desc())
        )
        return list(result.scalars().all())


async def get_active_plans() -> list[Plan]:
    async with get_session() as session:
        result = await session.execute(
            select(Plan).where(Plan.is_active == True).order_by(Plan.price)
        )
        return list(result.scalars().all())


async def get_plan(plan_id: int) -> Optional[Plan]:
    async with get_session() as session:
        result = await session.execute(select(Plan).where(Plan.id == plan_id))
        return result.scalar_one_or_none()


async def get_all_plans() -> list[Plan]:
    async with get_session() as session:
        result = await session.execute(select(Plan).order_by(Plan.price))
        return list(result.scalars().all())


async def create_plan(
    name: str,
    price: int,
    duration_days: int,
    description: str = "",
) -> Plan:
    async with get_session() as session:
        plan = Plan(
            name=name,
            price=price,
            duration_days=duration_days,
            is_active=True,
            description=description,
        )
        session.add(plan)
        await session.flush()
        return plan


async def update_plan(
    plan_id: int,
    name: str | None = None,
    price: int | None = None,
    duration_days: int | None = None,
    is_active: bool | None = None,
    description: str | None = None,
) -> Optional[Plan]:
    async with get_session() as session:
        result = await session.execute(select(Plan).where(Plan.id == plan_id))
        plan = result.scalar_one_or_none()
        if not plan:
            return None
        if name is not None:
            plan.name = name
        if price is not None:
            plan.price = price
        if duration_days is not None:
            plan.duration_days = duration_days
        if is_active is not None:
            plan.is_active = is_active
        if description is not None:
            plan.description = description
        return plan


def format_expiry(sub: Subscription) -> str:
    """Return a human-readable expiry string in IST. Safe for both SQLite (naive) and PostgreSQL (aware) datetimes."""
    ist_offset = timedelta(hours=5, minutes=30)
    # Normalize to UTC-aware before any comparison
    expires_aware = ensure_utc(sub.expires_at)
    if expires_aware is None:
        return "Unknown"
    # Lifetime check: more than ~50 years from now
    if expires_aware > datetime.now(timezone.utc) + timedelta(days=18250):
        return "Lifetime ♾️"
    expiry_ist = expires_aware + ist_offset
    return expiry_ist.strftime("%d %b %Y, %I:%M %p IST")
