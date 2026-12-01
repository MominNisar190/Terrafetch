"""
TerraFetch – Admin notification helpers (new payments, etc.)
"""
from __future__ import annotations

from aiogram import Bot
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, User
from aiogram.utils.keyboard import InlineKeyboardBuilder

import config
from database.models import Payment, Plan
from services.admin_service import list_admins
from utils.logger import get_logger

log = get_logger(__name__)


async def notify_admins_new_payment(
    bot: Bot,
    payment: Payment,
    plan: Plan,
    user: User,
) -> None:
    """Broadcast a pending UPI payment notification to all active admins."""
    admin_list = await list_admins()
    admin_ids = {a.telegram_id for a in admin_list} | set(config.OWNER_TELEGRAM_IDS)

    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Approve", callback_data=f"admin_approve_payment:{payment.id}")
    builder.button(text="❌ Reject", callback_data=f"admin_reject_payment:{payment.id}")
    builder.button(text="👤 View User", callback_data=f"admin_view_user:{user.id}")
    builder.adjust(2, 1)
    kb = builder.as_markup()

    username_display = f"@{user.username}" if user.username else "No username"
    text = (
        f"🔔 <b>New Manual Payment Pending</b>\n\n"
        f"👤 User: {user.first_name} ({username_display})\n"
        f"🆔 TG ID: <code>{user.id}</code>\n"
        f"📋 Plan: <b>{plan.name}</b>\n"
        f"💰 Amount: <b>₹{payment.amount}</b>\n"
        f"🔖 UTR: <code>{payment.utr_reference}</code>\n"
        f"🆔 Payment #: <code>{payment.id}</code>"
    )

    for admin_id in admin_ids:
        try:
            await bot.send_message(admin_id, text, parse_mode="HTML", reply_markup=kb)
        except Exception as e:
            log.warning(f"Could not notify admin {admin_id}: {e}")


async def notify_user_payment_approved(bot: Bot, telegram_user_id: int, plan_name: str, expiry_str: str) -> None:
    try:
        await bot.send_message(
            telegram_user_id,
            f"🎉 <b>Payment Approved!</b>\n\n"
            f"Your <b>{plan_name}</b> subscription is now active.\n"
            f"⏰ Expires: <b>{expiry_str}</b>\n\n"
            f"Send a TeraBox or TeraShare link to start downloading!",
            parse_mode="HTML",
        )
    except Exception as e:
        log.warning(f"Could not notify user {telegram_user_id} of approval: {e}")


async def notify_user_payment_rejected(bot: Bot, telegram_user_id: int, reason: str = "") -> None:
    try:
        reason_text = f"\nReason: {reason}" if reason else ""
        await bot.send_message(
            telegram_user_id,
            f"❌ <b>Payment Rejected</b>\n\n"
            f"Your payment could not be verified.{reason_text}\n\n"
            f"If you believe this is an error, contact support: @{config.SUPPORT_USERNAME}",
            parse_mode="HTML",
        )
    except Exception as e:
        log.warning(f"Could not notify user {telegram_user_id} of rejection: {e}")
