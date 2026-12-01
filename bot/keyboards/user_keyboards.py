"""
TerraFetch – User-facing inline keyboards.
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
from aiogram.utils.keyboard import InlineKeyboardBuilder

from database.models import Plan


def welcome_keyboard(plans: list[Plan]) -> InlineKeyboardMarkup:
    """Keyboard shown to users without an active subscription."""
    builder = InlineKeyboardBuilder()
    for plan in plans:
        builder.button(
            text=f"💳 Buy {plan.name} – ₹{plan.price}",
            callback_data=f"buy_plan:{plan.id}",
        )
    builder.button(text="👤 My Account", callback_data="my_account")
    builder.button(text="🔑 Redeem Key", callback_data="redeem_key")
    builder.button(text="❓ Help & Support", callback_data="help_support")
    builder.adjust(1)
    return builder.as_markup()


def active_subscription_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⬇️ Download File", callback_data="download_file")
    builder.button(text="👤 My Account", callback_data="my_account")
    builder.button(text="🔑 Redeem Key", callback_data="redeem_key")
    builder.button(text="🔄 Renew Plan", callback_data="renew_plan")
    builder.button(text="❓ Help & Support", callback_data="help_support")
    builder.adjust(1)
    return builder.as_markup()


def plan_purchase_keyboard(plan: Plan) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    if True:  # Razorpay option (shown when configured)
        builder.button(
            text="💳 Pay with Razorpay",
            callback_data=f"pay_razorpay:{plan.id}",
        )
    builder.button(
        text="📱 Pay via UPI (Manual)",
        callback_data=f"pay_upi:{plan.id}",
    )
    builder.button(text="◀️ Back", callback_data="back_to_start")
    builder.adjust(1)
    return builder.as_markup()


def upi_payment_keyboard(plan: Plan) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(
        text="✅ I've Paid – Submit UTR",
        callback_data=f"submit_utr:{plan.id}",
    )
    builder.button(text="◀️ Back", callback_data="back_to_start")
    builder.adjust(1)
    return builder.as_markup()


def back_to_start_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🏠 Back to Start", callback_data="back_to_start")
    builder.adjust(1)
    return builder.as_markup()


def cancel_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="❌ Cancel", callback_data="cancel_action")
    builder.adjust(1)
    return builder.as_markup()
