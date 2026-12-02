"""
TerraFetch – User-facing inline keyboards.
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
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
    builder.button(text="👤 My Account",    callback_data="my_account")
    builder.button(text="🔑 Redeem Key",    callback_data="redeem_key")
    builder.button(text="❓ Help & Support", callback_data="help_support")
    builder.adjust(1)
    return builder.as_markup()


def active_subscription_keyboard() -> InlineKeyboardMarkup:
    """Main menu for users with active subscription — platform selector."""
    builder = InlineKeyboardBuilder()
    builder.button(text="📦 TeraBox",          callback_data="platform:terabox")
    builder.button(text="🗂 TeraShare",         callback_data="platform:terashare")
    builder.button(text="📸 Instagram Reel",    callback_data="platform:instagram")
    builder.button(text="▶️ YouTube",           callback_data="platform:youtube")
    builder.button(text="👤 My Account",        callback_data="my_account")
    builder.button(text="🔄 Renew Plan",        callback_data="renew_plan")
    builder.button(text="❓ Help & Support",    callback_data="help_support")
    builder.adjust(2, 2, 1, 1, 1)
    return builder.as_markup()


def platform_keyboard() -> InlineKeyboardMarkup:
    """Platform selection only."""
    builder = InlineKeyboardBuilder()
    builder.button(text="📦 TeraBox",          callback_data="platform:terabox")
    builder.button(text="🗂 TeraShare",         callback_data="platform:terashare")
    builder.button(text="📸 Instagram Reel",    callback_data="platform:instagram")
    builder.button(text="▶️ YouTube",           callback_data="platform:youtube")
    builder.button(text="◀️ Back",              callback_data="back_to_start")
    builder.adjust(2, 2, 1)
    return builder.as_markup()


def quality_keyboard(platform: str, url: str) -> InlineKeyboardMarkup:
    """Quality selection after link is verified."""
    import hashlib
    # Store URL as short hash to keep callback_data short
    url_hash = hashlib.md5(url.encode()).hexdigest()[:12]

    builder = InlineKeyboardBuilder()
    builder.button(text="🔵 Low Quality",          callback_data=f"quality:{platform}:low:{url_hash}")
    builder.button(text="🟡 Medium Quality",        callback_data=f"quality:{platform}:mid:{url_hash}")
    builder.button(text="🟢 High Quality (Original)", callback_data=f"quality:{platform}:high:{url_hash}")
    builder.button(text="❌ Cancel",               callback_data="cancel_action")
    builder.adjust(1)
    return builder.as_markup()


def plan_purchase_keyboard(plan: Plan) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="💳 Pay with Razorpay",   callback_data=f"pay_razorpay:{plan.id}")
    builder.button(text="📱 Pay via UPI (Manual)", callback_data=f"pay_upi:{plan.id}")
    builder.button(text="◀️ Back",                 callback_data="back_to_start")
    builder.adjust(1)
    return builder.as_markup()


def upi_payment_keyboard(plan: Plan) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ I've Paid – Submit UTR", callback_data=f"submit_utr:{plan.id}")
    builder.button(text="◀️ Back",                   callback_data="back_to_start")
    builder.adjust(1)
    return builder.as_markup()


def back_to_start_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="🏠 Back to Home", callback_data="back_to_start")
    builder.adjust(1)
    return builder.as_markup()


def back_to_platforms_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="◀️ Back to Platforms", callback_data="back_to_platforms")
    builder.button(text="🏠 Home",               callback_data="back_to_start")
    builder.adjust(2)
    return builder.as_markup()


def cancel_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="❌ Cancel", callback_data="cancel_action")
    builder.adjust(1)
    return builder.as_markup()
