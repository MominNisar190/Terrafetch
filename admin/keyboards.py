"""
TerraFetch – Admin panel keyboards.
"""
from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder


def admin_main_menu() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📊 Dashboard", callback_data="adm:dashboard")
    builder.button(text="🔑 Generate Keys", callback_data="adm:gen_keys")
    builder.button(text="🗂 Manage Keys", callback_data="adm:manage_keys")
    builder.button(text="👥 Manage Users", callback_data="adm:manage_users")
    builder.button(text="📋 Subscriptions", callback_data="adm:subscriptions")
    builder.button(text="💳 Payment Management", callback_data="adm:payments")
    builder.button(text="📈 Download Stats", callback_data="adm:dl_stats")
    builder.button(text="📥 Download History", callback_data="adm:dl_history")
    builder.button(text="🛡 Manage Admins", callback_data="adm:manage_admins")
    builder.button(text="⚙️ Bot Settings", callback_data="adm:settings")
    builder.button(text="📝 Activity Logs", callback_data="adm:logs")
    builder.button(text="👤 User Mode", callback_data="adm:user_mode")
    builder.button(text="🚪 Close Menu", callback_data="adm:close")
    builder.adjust(2, 2, 2, 2, 2, 2, 1)
    return builder.as_markup()


def admin_back() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="◀️ Admin Menu", callback_data="adm:menu")
    builder.adjust(1)
    return builder.as_markup()


def keygen_quantity_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for qty in [1, 10, 50, 100]:
        builder.button(text=str(qty), callback_data=f"adm:kq:{qty}")
    builder.button(text="Custom", callback_data="adm:kq:custom")
    builder.button(text="◀️ Back", callback_data="adm:menu")
    builder.adjust(4, 1, 1)
    return builder.as_markup()


def keygen_duration_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    durations = [("1 Day", "1d"), ("3 Days", "3d"), ("7 Days", "7d"),
                 ("15 Days", "15d"), ("30 Days", "30d"), ("90 Days", "90d"), ("Custom", "custom")]
    for label, val in durations:
        builder.button(text=label, callback_data=f"adm:kd:{val}")
    builder.button(text="◀️ Back", callback_data="adm:gen_keys")
    builder.adjust(3, 3, 1, 1)
    return builder.as_markup()


def keygen_redeem_window_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    windows = [("7 Days", "7"), ("14 Days", "14"), ("30 Days", "30"), ("90 Days", "90"), ("Lifetime", "0")]
    for label, val in windows:
        builder.button(text=label, callback_data=f"adm:krw:{val}")
    builder.button(text="◀️ Back", callback_data="adm:gen_keys")
    builder.adjust(3, 2, 1)
    return builder.as_markup()


def confirm_keygen_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Generate", callback_data="adm:kconfirm")
    builder.button(text="❌ Cancel", callback_data="adm:menu")
    builder.adjust(2)
    return builder.as_markup()


def payment_management_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="⏳ Pending (UPI)", callback_data="adm:pay:pending")
    builder.button(text="✅ Successful", callback_data="adm:pay:successful")
    builder.button(text="❌ Failed", callback_data="adm:pay:failed")
    builder.button(text="🚫 Rejected", callback_data="adm:pay:rejected")
    builder.button(text="📊 Stats", callback_data="adm:pay:stats")
    builder.button(text="◀️ Admin Menu", callback_data="adm:menu")
    builder.adjust(2, 2, 1, 1)
    return builder.as_markup()


def payment_action_keyboard(payment_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✅ Approve", callback_data=f"admin_approve_payment:{payment_id}")
    builder.button(text="❌ Reject", callback_data=f"admin_reject_payment:{payment_id}")
    builder.button(text="◀️ Back", callback_data="adm:pay:pending")
    builder.adjust(2, 1)
    return builder.as_markup()


def user_action_keyboard(target_user_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Details", callback_data=f"adm:user:{target_user_id}:info")
    builder.button(text="➕ Extend Sub", callback_data=f"adm:user:{target_user_id}:extend")
    builder.button(text="❌ Revoke Sub", callback_data=f"adm:user:{target_user_id}:revoke")
    builder.button(text="🚫 Suspend/Ban", callback_data=f"adm:user:{target_user_id}:ban")
    builder.button(text="✅ Unban", callback_data=f"adm:user:{target_user_id}:unban")
    builder.button(text="◀️ Users", callback_data="adm:manage_users")
    builder.adjust(2, 2, 1, 1)
    return builder.as_markup()


def manage_admins_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="➕ Add Admin", callback_data="adm:admin:add")
    builder.button(text="📋 List Admins", callback_data="adm:admin:list")
    builder.button(text="❌ Remove Admin", callback_data="adm:admin:remove")
    builder.button(text="◀️ Back", callback_data="adm:menu")
    builder.adjust(2, 1, 1)
    return builder.as_markup()


def bot_settings_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="📋 Manage Plans", callback_data="adm:settings:plans")
    builder.button(text="🔄 Renewal Mode", callback_data="adm:settings:renewal")
    builder.button(text="🔧 Maintenance Mode", callback_data="adm:settings:maintenance")
    builder.button(text="◀️ Back", callback_data="adm:menu")
    builder.adjust(2, 1, 1)
    return builder.as_markup()


def plans_keyboard(plans: list) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    for plan in plans:
        status = "✅" if plan.is_active else "❌"
        builder.button(
            text=f"{status} {plan.name} – ₹{plan.price} ({plan.duration_days}d)",
            callback_data=f"adm:plan:{plan.id}",
        )
    builder.button(text="➕ New Plan", callback_data="adm:plan:new")
    builder.button(text="◀️ Back", callback_data="adm:settings")
    builder.adjust(1)
    return builder.as_markup()


def plan_edit_keyboard(plan_id: int) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="✏️ Edit Name", callback_data=f"adm:plan:{plan_id}:name")
    builder.button(text="💰 Edit Price", callback_data=f"adm:plan:{plan_id}:price")
    builder.button(text="⏱ Edit Duration", callback_data=f"adm:plan:{plan_id}:duration")
    builder.button(text="🔄 Toggle Active", callback_data=f"adm:plan:{plan_id}:toggle")
    builder.button(text="◀️ Back", callback_data="adm:settings:plans")
    builder.adjust(2, 2, 1)
    return builder.as_markup()


def keys_filter_keyboard() -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()
    builder.button(text="All", callback_data="adm:keys:all")
    builder.button(text="Active", callback_data="adm:keys:active")
    builder.button(text="Expired", callback_data="adm:keys:expired")
    builder.button(text="Disabled", callback_data="adm:keys:disabled")
    builder.button(text="Unused", callback_data="adm:keys:unused")
    builder.button(text="◀️ Back", callback_data="adm:menu")
    builder.adjust(3, 2, 1)
    return builder.as_markup()
