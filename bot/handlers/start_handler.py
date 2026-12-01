"""
TerraFetch – /start and account handlers for regular users.
"""
from __future__ import annotations

from aiogram import Router
from aiogram.filters import CommandStart, Command
from aiogram.types import Message, CallbackQuery
from aiogram.fsm.context import FSMContext

from services.subscription_service import (
    has_active_subscription,
    get_active_subscription,
    get_active_plans,
    format_expiry,
)
from services.user_service import get_user
from bot.keyboards.user_keyboards import (
    welcome_keyboard,
    active_subscription_keyboard,
    back_to_start_keyboard,
)
import config

router = Router()


async def _send_start(message: Message, user_id: int) -> None:
    plans = await get_active_plans()
    has_access = await has_active_subscription(user_id)

    if has_access:
        sub = await get_active_subscription(user_id)
        plan_name = "Lifetime Access"
        expiry_str = "Lifetime"
        if sub:
            if sub.plan:
                plan_name = sub.plan.name
            try:
                expiry_str = format_expiry(sub)
            except Exception:
                expiry_str = "Lifetime"
        text = (
            f"👋 <b>Welcome back to {config.BOT_NAME}!</b>\n\n"
            f"✅ <b>Subscription Active</b>\n"
            f"📋 Plan: <b>{plan_name}</b>\n"
            f"⏰ Expires: <b>{expiry_str}</b>\n\n"
            f"Send a TeraBox or TeraShare link to download your file."
        )
        await message.answer(text, parse_mode="HTML", reply_markup=active_subscription_keyboard())
    else:
        text = (
            f"👋 <b>Welcome to {config.BOT_NAME}!</b>\n\n"
            f"Download files from <b>TeraBox</b> and <b>TeraShare</b> directly to Telegram.\n\n"
            f"<b>Choose your subscription plan to continue.</b>"
        )
        await message.answer(text, parse_mode="HTML", reply_markup=welcome_keyboard(plans))


@router.message(CommandStart())
async def cmd_start(message: Message, state: FSMContext) -> None:
    await state.clear()
    user_id = message.from_user.id
    # Redirect admins to admin panel
    from services.admin_service import is_admin
    if await is_admin(user_id):
        from admin.telegram_admin import send_admin_menu
        await send_admin_menu(message)
        return
    await _send_start(message, user_id)


@router.message(Command("account"))
async def cmd_account(message: Message) -> None:
    user_id = message.from_user.id
    user = await get_user(user_id)
    sub = await get_active_subscription(user_id)

    username_display = f"@{user.username}" if user and user.username else "No username"
    name_display = user.first_name if user else "Unknown"

    if sub:
        plan_name = sub.plan.name if sub.plan else "Key Access"
        expiry_str = format_expiry(sub)
        status_text = (
            f"✅ <b>Active</b>\n"
            f"📋 Plan: <b>{plan_name}</b>\n"
            f"⏰ Expires: <b>{expiry_str}</b>"
        )
    else:
        status_text = "❌ <b>No active subscription</b>"

    text = (
        f"👤 <b>My Account</b>\n\n"
        f"🆔 Telegram ID: <code>{user_id}</code>\n"
        f"👤 Name: {name_display}\n"
        f"📱 Username: {username_display}\n\n"
        f"<b>Subscription Status:</b>\n{status_text}"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=back_to_start_keyboard())


@router.message(Command("status"))
async def cmd_status(message: Message) -> None:
    await cmd_account(message)


@router.message(Command("id"))
async def cmd_id(message: Message) -> None:
    uid = message.from_user.id
    username = message.from_user.username or "none"
    await message.answer(
        f"🆔 Your Telegram ID: <code>{uid}</code>\n"
        f"👤 Username: @{username}",
        parse_mode="HTML",
    )


@router.message(Command("help"))
async def cmd_help(message: Message) -> None:
    text = (
        f"<b>ℹ️ {config.BOT_NAME} Help</b>\n\n"
        f"<b>Commands:</b>\n"
        f"/start – Main menu\n"
        f"/account – View your subscription\n"
        f"/status – Same as /account\n"
        f"/redeem – Redeem a verification key\n"
        f"/history – Your download history\n"
        f"/id – Show your Telegram ID\n"
        f"/help – This help message\n\n"
        f"<b>How to download:</b>\n"
        f"1. Purchase or redeem a subscription plan.\n"
        f"2. Send a TeraBox or TeraShare public share link.\n"
        f"3. The bot will download and send the file directly here.\n\n"
        f"<b>Support:</b> @{config.SUPPORT_USERNAME}"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=back_to_start_keyboard())


@router.message(Command("history"))
async def cmd_history(message: Message) -> None:
    from services.download_service import get_user_download_history
    from utils.logger import get_logger
    downloads = await get_user_download_history(message.from_user.id, limit=10)
    if not downloads:
        await message.answer("📭 No downloads yet.", reply_markup=back_to_start_keyboard())
        return

    lines = ["<b>📥 Your Last 10 Downloads:</b>\n"]
    for dl in downloads:
        status_icon = {"completed": "✅", "failed": "❌", "queued": "⏳", "downloading": "⬇️", "uploading": "📤", "cancelled": "🚫"}.get(dl.status.value, "❓")
        name = dl.file_name or dl.original_url[:40]
        lines.append(f"{status_icon} <code>{name}</code> ({dl.provider})")

    await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=back_to_start_keyboard())


# ── Callback handlers ─────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "back_to_start")
async def cb_back_to_start(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    plans = await get_active_plans()
    has_access = await has_active_subscription(callback.from_user.id)
    if has_access:
        sub = await get_active_subscription(callback.from_user.id)
        plan_name = "Lifetime Access"
        expiry_str = "Lifetime"
        if sub:
            if sub.plan:
                plan_name = sub.plan.name
            try:
                expiry_str = format_expiry(sub)
            except Exception:
                expiry_str = "Lifetime"
        text = (
            f"👋 <b>Welcome back to {config.BOT_NAME}!</b>\n\n"
            f"✅ <b>Subscription Active</b>\n"
            f"📋 Plan: <b>{plan_name}</b>\n"
            f"⏰ Expires: <b>{expiry_str}</b>"
        )
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=active_subscription_keyboard())
    else:
        text = (
            f"👋 <b>Welcome to {config.BOT_NAME}!</b>\n\n"
            f"Download files from <b>TeraBox</b> and <b>TeraShare</b> directly to Telegram.\n\n"
            f"<b>Choose your subscription plan to continue.</b>"
        )
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=welcome_keyboard(plans))


@router.callback_query(lambda c: c.data == "my_account")
async def cb_my_account(callback: CallbackQuery) -> None:
    await callback.answer()
    user_id = callback.from_user.id
    user = await get_user(user_id)
    sub = await get_active_subscription(user_id)
    username_display = f"@{user.username}" if user and user.username else "No username"
    name_display = user.first_name if user else "Unknown"
    if sub:
        plan_name = "Lifetime Access"
        expiry_str = "Lifetime"
        if sub.plan:
            plan_name = sub.plan.name
        try:
            expiry_str = format_expiry(sub)
        except Exception:
            expiry_str = "Lifetime"
        status_text = f"✅ <b>Active</b>\n📋 Plan: <b>{plan_name}</b>\n⏰ Expires: <b>{expiry_str}</b>"
    else:
        status_text = "❌ <b>No active subscription</b>"
    text = (
        f"👤 <b>My Account</b>\n\n"
        f"🆔 ID: <code>{user_id}</code>\n"
        f"👤 Name: {name_display}\n"
        f"📱 Username: {username_display}\n\n"
        f"<b>Subscription:</b>\n{status_text}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_start_keyboard())


@router.callback_query(lambda c: c.data == "help_support")
async def cb_help(callback: CallbackQuery) -> None:
    await callback.answer()
    text = (
        f"<b>ℹ️ Help & Support</b>\n\n"
        f"For support, contact: @{config.SUPPORT_USERNAME}\n\n"
        f"Use /help for the full command list."
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=back_to_start_keyboard())


@router.callback_query(lambda c: c.data == "download_file")
async def cb_download_prompt(callback: CallbackQuery) -> None:
    await callback.answer()
    has_access = await has_active_subscription(callback.from_user.id)
    if not has_access:
        await callback.message.edit_text(
            "❌ Your subscription has expired. Please renew to continue.",
            reply_markup=back_to_start_keyboard(),
        )
        return
    await callback.message.edit_text(
        "📎 <b>Send your TeraBox or TeraShare link now.</b>\n\n"
        "I'll process it and send the file directly here.",
        parse_mode="HTML",
        reply_markup=back_to_start_keyboard(),
    )


@router.callback_query(lambda c: c.data == "renew_plan")
async def cb_renew(callback: CallbackQuery) -> None:
    await callback.answer()
    plans = await get_active_plans()
    text = "🔄 <b>Renew your subscription</b>\n\nChoose a plan:"
    await callback.message.edit_text(
        text, parse_mode="HTML", reply_markup=welcome_keyboard(plans)
    )


@router.callback_query(lambda c: c.data == "cancel_action")
async def cb_cancel(callback: CallbackQuery, state: FSMContext) -> None:
    await state.clear()
    await callback.answer("Cancelled.")
    await callback.message.edit_text("❌ Action cancelled.", reply_markup=back_to_start_keyboard())
