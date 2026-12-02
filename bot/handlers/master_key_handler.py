"""
TerraFetch – Master key handler.

Two permanent built-in keys that work without going through the
normal verification key system:

  #0000#  →  Instant lifetime user access (permanent subscription)
  #9999#  →  Instant admin login (grants admin role for the session)

These keys are hardcoded and never stored in the database.
Only the bot owner should know them.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from database.database import get_session
from database.models import (
    Subscription, SubscriptionSource, SubscriptionStatus,
    Admin, AdminRole,
)
from services.subscription_service import get_active_subscription, format_expiry
from services.admin_service import is_admin
from bot.keyboards.user_keyboards import active_subscription_keyboard
from admin.telegram_admin import send_admin_menu
from utils.logger import get_logger
from utils.dt import ensure_utc
import config

log = get_logger(__name__)
router = Router()

# ── Master key constants ──────────────────────────────────────────────────────
MASTER_USER_KEY  = "#0000#"   # grants permanent user access
MASTER_ADMIN_KEY = "#9999#"   # grants admin role instantly


@router.message(lambda m: m.text and m.text.strip() in (MASTER_USER_KEY, MASTER_ADMIN_KEY))
async def handle_master_key(message: Message, state: FSMContext) -> None:
    await state.clear()
    key = message.text.strip()
    user_id = message.from_user.id

    # ── #0000# → Permanent user access ───────────────────────────────────────
    if key == MASTER_USER_KEY:
        # Check if already has an active sub — normalize to UTC-aware for SQLite safety
        existing = await get_active_subscription(user_id)
        existing_expires = ensure_utc(existing.expires_at) if existing else None
        if existing_expires and existing_expires > datetime.now(timezone.utc) + timedelta(days=36500):
            await message.answer(
                "✅ <b>You already have permanent access.</b>",
                parse_mode="HTML",
                reply_markup=active_subscription_keyboard(),
            )
            return

        # Grant lifetime subscription (100 years)
        starts_at  = datetime.now(timezone.utc)
        expires_at = starts_at + timedelta(days=36500)  # ~100 years

        async with get_session() as session:
            sub = Subscription(
                telegram_user_id=user_id,
                plan_id=None,
                source=SubscriptionSource.manual,
                starts_at=starts_at,
                expires_at=expires_at,
                status=SubscriptionStatus.active,
            )
            session.add(sub)

        log.info(f"Master key #0000# used by {user_id} — permanent access granted.")

        ist_offset = timedelta(hours=5, minutes=30)
        expiry_str = (expires_at + ist_offset).strftime("%d %b %Y")

        await message.answer(
            f"🔓 <b>Permanent Access Granted!</b>\n\n"
            f"✅ Your account now has <b>lifetime access</b> to TerraFetch.\n"
            f"⏰ Expires: <b>{expiry_str}</b>\n\n"
            f"Send any TeraBox or TeraShare link to start downloading.",
            parse_mode="HTML",
            reply_markup=active_subscription_keyboard(),
        )

    # ── #9999# → Admin login ──────────────────────────────────────────────────
    elif key == MASTER_ADMIN_KEY:
        already_admin = await is_admin(user_id)

        if not already_admin:
            # Add as admin in DB
            async with get_session() as session:
                from sqlalchemy import select
                result = await session.execute(
                    select(Admin).where(Admin.telegram_id == user_id)
                )
                existing_admin = result.scalar_one_or_none()

                if existing_admin:
                    existing_admin.is_active = True
                    existing_admin.role = AdminRole.admin
                else:
                    session.add(Admin(
                        telegram_id=user_id,
                        username=message.from_user.username,
                        role=AdminRole.admin,
                        is_active=True,
                        added_by=user_id,
                    ))

            log.info(f"Master key #9999# used by {user_id} — admin role granted.")

            await message.answer(
                "🛡 <b>Admin Access Granted!</b>\n\n"
                "You now have admin privileges.\n"
                "Opening admin dashboard…",
                parse_mode="HTML",
            )
        else:
            await message.answer(
                "🛡 <b>Admin access confirmed.</b>\nOpening dashboard…",
                parse_mode="HTML",
            )

        # Open admin dashboard
        await send_admin_menu(message)
