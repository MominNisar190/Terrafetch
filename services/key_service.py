"""
TerraFetch – Verification key service.
Generate, validate, redeem, and manage keys.
"""
from __future__ import annotations

import csv
import io
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select, and_

from database.database import get_session
from database.models import VerificationKey, KeyRedemption, Subscription, SubscriptionSource, SubscriptionStatus
from utils.security import generate_keys_batch, hash_key
from utils.logger import get_logger
from utils.dt import ensure_utc

log = get_logger(__name__)


async def generate_keys(
    count: int,
    access_duration_days: int,
    access_duration_hours: int = 0,
    max_uses: int = 1,
    redeem_by_days: int | None = None,
    redeem_by_dt: datetime | None = None,
    note: str = "",
    created_by: int = 0,
) -> list[str]:
    """
    Generate `count` unique keys, store their hashes, return plaintext list.
    redeem_by_days: days from now until last allowed redemption.
    redeem_by_dt: explicit datetime (overrides redeem_by_days).
    """
    plaintexts = generate_keys_batch(count)
    now = datetime.now(timezone.utc)

    if redeem_by_dt:
        redeem_by = redeem_by_dt
    elif redeem_by_days:
        redeem_by = now + timedelta(days=redeem_by_days)
    else:
        redeem_by = None  # lifetime redemption window

    async with get_session() as session:
        for key_text in plaintexts:
            h = hash_key(key_text)
            prefix = key_text[:7]  # "TF-XXXX"
            vk = VerificationKey(
                key_hash=h,
                key_prefix=prefix,
                access_duration_days=access_duration_days,
                access_duration_hours=access_duration_hours,
                max_uses=max_uses,
                current_uses=0,
                redeem_by=redeem_by,
                is_active=True,
                note=note,
                created_by=created_by,
            )
            session.add(vk)

    log.info(f"Admin {created_by} generated {count} key(s), duration={access_duration_days}d{access_duration_hours}h")
    return plaintexts


async def redeem_key(
    plaintext_key: str,
    telegram_user_id: int,
) -> tuple[bool, str]:
    """
    Attempt to redeem a key for a user.
    Returns (success, message).
    """
    h = hash_key(plaintext_key.upper().strip())
    now = datetime.now(timezone.utc)

    async with get_session() as session:
        result = await session.execute(
            select(VerificationKey).where(VerificationKey.key_hash == h)
        )
        vk = result.scalar_one_or_none()

        if not vk:
            return False, "❌ Invalid key. Please check and try again."

        if not vk.is_active:
            return False, "❌ This key has been disabled by the administrator."

        # Normalize redeem_by to UTC-aware before comparison (SQLite returns naive)
        redeem_by_aware = ensure_utc(vk.redeem_by)
        if redeem_by_aware and redeem_by_aware < now:
            return False, "❌ This key has expired and can no longer be redeemed."

        if vk.current_uses >= vk.max_uses:
            return False, "❌ This key has already reached its maximum usage limit."

        # Check if this user already redeemed this key
        dup = await session.execute(
            select(KeyRedemption).where(
                and_(
                    KeyRedemption.key_id == vk.id,
                    KeyRedemption.telegram_user_id == telegram_user_id,
                )
            )
        )
        if dup.scalar_one_or_none():
            return False, "❌ You have already redeemed this key."

        # Calculate access window
        duration = timedelta(
            days=vk.access_duration_days,
            hours=vk.access_duration_hours,
        )

        # Stack on top of any existing active subscription
        active_sub = await _get_active_sub_in_session(session, telegram_user_id)
        if active_sub:
            # normalize to UTC-aware (SQLite may return naive)
            access_starts = ensure_utc(active_sub.expires_at) or now
        else:
            access_starts = now
        access_expires = access_starts + duration

        # Record redemption
        redemption = KeyRedemption(
            key_id=vk.id,
            telegram_user_id=telegram_user_id,
            access_expires_at=access_expires,
        )
        session.add(redemption)

        # Create subscription record
        sub = Subscription(
            telegram_user_id=telegram_user_id,
            plan_id=None,
            source=SubscriptionSource.key,
            starts_at=access_starts,
            expires_at=access_expires,
            status=SubscriptionStatus.active,
        )
        session.add(sub)

        # Increment usage
        vk.current_uses += 1

        from datetime import timedelta as td
        ist_offset = td(hours=5, minutes=30)
        expiry_str = (access_expires + ist_offset).strftime("%d %b %Y, %I:%M %p IST")

        log.info(f"User {telegram_user_id} redeemed key {vk.key_prefix}*** → expires {access_expires.isoformat()}")
        return True, f"✅ Key redeemed successfully!\n\nAccess granted until: *{expiry_str}*"


async def _get_active_sub_in_session(session, telegram_user_id: int) -> Optional[Subscription]:
    now = datetime.now(timezone.utc)
    result = await session.execute(
        select(Subscription).where(
            and_(
                Subscription.telegram_user_id == telegram_user_id,
                Subscription.status == SubscriptionStatus.active,
                Subscription.expires_at > now,
            )
        ).order_by(Subscription.expires_at.desc())
    )
    return result.scalars().first()


async def get_key_by_hash(h: str) -> Optional[VerificationKey]:
    async with get_session() as session:
        result = await session.execute(
            select(VerificationKey).where(VerificationKey.key_hash == h)
        )
        return result.scalar_one_or_none()


async def list_keys(
    filter_status: str = "all",
    limit: int = 20,
    offset: int = 0,
) -> list[VerificationKey]:
    """filter_status: all | active | expired | disabled | unused"""
    now = datetime.now(timezone.utc)
    async with get_session() as session:
        q = select(VerificationKey).order_by(VerificationKey.created_at.desc())
        if filter_status == "active":
            q = q.where(
                and_(
                    VerificationKey.is_active == True,
                    (VerificationKey.redeem_by == None) | (VerificationKey.redeem_by > now),
                    VerificationKey.current_uses < VerificationKey.max_uses,
                )
            )
        elif filter_status == "expired":
            q = q.where(
                and_(
                    VerificationKey.redeem_by != None,
                    VerificationKey.redeem_by <= now,
                )
            )
        elif filter_status == "disabled":
            q = q.where(VerificationKey.is_active == False)
        elif filter_status == "unused":
            q = q.where(VerificationKey.current_uses == 0)

        result = await session.execute(q.limit(limit).offset(offset))
        return list(result.scalars().all())


async def toggle_key(key_id: int, is_active: bool, admin_id: int) -> bool:
    async with get_session() as session:
        result = await session.execute(
            select(VerificationKey).where(VerificationKey.id == key_id)
        )
        vk = result.scalar_one_or_none()
        if not vk:
            return False
        vk.is_active = is_active
        log.info(f"Admin {admin_id} {'enabled' if is_active else 'disabled'} key id={key_id}")
        return True


async def delete_key(key_id: int, admin_id: int) -> bool:
    async with get_session() as session:
        result = await session.execute(
            select(VerificationKey).where(VerificationKey.id == key_id)
        )
        vk = result.scalar_one_or_none()
        if not vk:
            return False
        await session.delete(vk)
        log.info(f"Admin {admin_id} deleted key id={key_id}")
        return True


async def get_key_redemptions(key_id: int) -> list[KeyRedemption]:
    async with get_session() as session:
        result = await session.execute(
            select(KeyRedemption).where(KeyRedemption.key_id == key_id)
        )
        return list(result.scalars().all())


def export_keys_txt(keys: list[str]) -> bytes:
    return "\n".join(keys).encode("utf-8")


def export_keys_csv(
    keys: list[str],
    access_days: int,
    max_uses: int,
    redeem_by: str,
) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["Key", "Access Duration (days)", "Max Uses", "Redeem By"])
    for k in keys:
        writer.writerow([k, access_days, max_uses, redeem_by])
    return buf.getvalue().encode("utf-8")


async def count_keys() -> dict:
    from sqlalchemy import func
    now = datetime.now(timezone.utc)
    async with get_session() as session:
        total = (await session.execute(select(func.count()).select_from(VerificationKey))).scalar_one()
        active = (await session.execute(
            select(func.count()).select_from(VerificationKey).where(
                and_(VerificationKey.is_active == True,
                     (VerificationKey.redeem_by == None) | (VerificationKey.redeem_by > now))
            )
        )).scalar_one()
        disabled = (await session.execute(
            select(func.count()).select_from(VerificationKey).where(VerificationKey.is_active == False)
        )).scalar_one()
        expired = (await session.execute(
            select(func.count()).select_from(VerificationKey).where(
                and_(VerificationKey.redeem_by != None, VerificationKey.redeem_by <= now)
            )
        )).scalar_one()
        return {"total": total, "active": active, "disabled": disabled, "expired": expired}
