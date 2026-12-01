"""
TerraFetch – Main Telegram admin dashboard handler.
Handles /admin command and all adm:* callback queries.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery, BufferedInputFile

import config
from admin.keyboards import (
    admin_main_menu, admin_back, keygen_quantity_keyboard,
    keygen_duration_keyboard, keygen_redeem_window_keyboard,
    confirm_keygen_keyboard, payment_management_keyboard,
    payment_action_keyboard, user_action_keyboard,
    manage_admins_keyboard, bot_settings_keyboard,
    plans_keyboard, plan_edit_keyboard, keys_filter_keyboard,
)
from admin.permissions import require_admin, require_owner
from services.admin_service import (
    log_action, get_recent_logs, list_admins,
    add_admin, remove_admin, get_admin_role,
)
from services.key_service import (
    generate_keys, list_keys, toggle_key, delete_key,
    export_keys_txt, export_keys_csv, count_keys,
)
from services.payment_service import (
    get_pending_manual_payments, get_payments_by_status,
    approve_manual_payment, reject_manual_payment,
    get_payment_by_id, payment_stats,
)
from services.subscription_service import (
    get_active_subscription, extend_subscription,
    revoke_subscription, get_subscription_history,
    get_all_plans, get_plan, create_plan, update_plan,
    format_expiry,
)
from services.user_service import (
    get_all_users, search_users, get_user,
    ban_user, unban_user, count_users,
)
from services.download_service import download_stats, get_all_downloads
from database.database import get_setting, set_setting
from database.models import PaymentStatus, SubscriptionSource
from utils.logger import get_logger

log = get_logger(__name__)
router = Router()


# ── FSM States ────────────────────────────────────────────────────────────────

class AdminStates(StatesGroup):
    # Key generation
    kg_custom_qty = State()
    kg_custom_duration = State()
    kg_max_uses = State()
    kg_note = State()

    # User management
    um_search = State()
    um_extend_days = State()
    um_ban_reason = State()

    # Payment reject
    pay_reject_reason = State()

    # Admin management
    adm_add_id = State()
    adm_remove_id = State()

    # Plan editing
    plan_edit_name = State()
    plan_edit_price = State()
    plan_edit_duration = State()
    plan_new_name = State()
    plan_new_price = State()
    plan_new_duration = State()

    # Settings
    settings_renewal = State()


# ── Helper: send/edit admin menu ──────────────────────────────────────────────

async def send_admin_menu(message: Message) -> None:
    role = await get_admin_role(message.from_user.id)
    total_users = await count_users()
    key_counts = await count_keys()
    dl = await download_stats()
    pay = await payment_stats()

    text = (
        f"<b>🛡 TerraFetch Admin Dashboard</b>\n\n"
        f"👤 Role: <b>{role.capitalize()}</b>\n"
        f"👥 Total Users: <b>{total_users}</b>\n"
        f"🔑 Keys: Active <b>{key_counts['active']}</b> / Total <b>{key_counts['total']}</b>\n"
        f"📥 Downloads: <b>{dl['completed']}</b> done, <b>{dl['failed']}</b> failed\n"
        f"💳 Pending Payments: <b>{pay.get('pending', 0)}</b>\n"
        f"💰 Total Revenue: <b>₹{pay.get('total_revenue', 0)}</b>"
    )
    await message.answer(text, parse_mode="HTML", reply_markup=admin_main_menu())


# ── /admin command ────────────────────────────────────────────────────────────

@router.message(Command("admin"))
async def cmd_admin(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    await state.clear()
    await send_admin_menu(message)


# ── Main menu callback ────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "adm:menu")
async def cb_admin_menu(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await state.clear()
    await callback.answer()
    role = await get_admin_role(callback.from_user.id)
    total_users = await count_users()
    key_counts = await count_keys()
    dl = await download_stats()
    pay = await payment_stats()
    text = (
        f"<b>🛡 TerraFetch Admin Dashboard</b>\n\n"
        f"👤 Role: <b>{role.capitalize()}</b>\n"
        f"👥 Total Users: <b>{total_users}</b>\n"
        f"🔑 Keys: Active <b>{key_counts['active']}</b> / Total <b>{key_counts['total']}</b>\n"
        f"📥 Downloads: <b>{dl['completed']}</b> done, <b>{dl['failed']}</b> failed\n"
        f"💳 Pending Payments: <b>{pay.get('pending', 0)}</b>\n"
        f"💰 Total Revenue: <b>₹{pay.get('total_revenue', 0)}</b>"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=admin_main_menu())


# ── Dashboard ─────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data == "adm:dashboard")
async def cb_dashboard(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    total_users = await count_users()
    key_counts = await count_keys()
    dl = await download_stats()
    pay = await payment_stats()
    admins = await list_admins()

    text = (
        f"<b>📊 Dashboard</b>\n\n"
        f"<b>Users</b>\n"
        f"  Total: {total_users}\n\n"
        f"<b>Verification Keys</b>\n"
        f"  Total: {key_counts['total']}\n"
        f"  Active: {key_counts['active']}\n"
        f"  Disabled: {key_counts['disabled']}\n"
        f"  Expired: {key_counts['expired']}\n\n"
        f"<b>Downloads</b>\n"
        f"  Completed: {dl['completed']}\n"
        f"  Failed: {dl['failed']}\n"
        f"  Total: {dl['total']}\n\n"
        f"<b>Payments</b>\n"
        f"  Pending: {pay.get('pending', 0)}\n"
        f"  Successful: {pay.get('successful', 0)}\n"
        f"  Failed: {pay.get('failed', 0)}\n"
        f"  Rejected: {pay.get('rejected', 0)}\n"
        f"  Total Revenue: ₹{pay.get('total_revenue', 0)}\n\n"
        f"<b>Admins active:</b> {len(admins)}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=admin_back())


# ══════════════════════════════════════════════════════════════════════════════
# KEY GENERATION
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:gen_keys")
async def cb_gen_keys(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    await state.clear()
    await callback.message.edit_text(
        "<b>🔑 Generate Verification Keys</b>\n\nSelect quantity:",
        parse_mode="HTML",
        reply_markup=keygen_quantity_keyboard(),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("adm:kq:"))
async def cb_keygen_qty(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    val = callback.data.split(":")[2]
    if val == "custom":
        await state.set_state(AdminStates.kg_custom_qty)
        await callback.message.edit_text(
            "Enter the number of keys to generate (1–500):",
            reply_markup=admin_back(),
        )
        return
    await state.update_data(key_qty=int(val))
    await callback.message.edit_text(
        f"Quantity: <b>{val}</b>\n\nSelect access duration:",
        parse_mode="HTML",
        reply_markup=keygen_duration_keyboard(),
    )


@router.message(AdminStates.kg_custom_qty)
async def receive_custom_qty(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = message.text.strip() if message.text else ""
    if not text.isdigit() or not (1 <= int(text) <= 500):
        await message.answer("Please enter a number between 1 and 500:")
        return
    await state.update_data(key_qty=int(text))
    await state.set_state(None)
    await message.answer(
        f"Quantity: <b>{text}</b>\n\nSelect access duration:",
        parse_mode="HTML",
        reply_markup=keygen_duration_keyboard(),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("adm:kd:"))
async def cb_keygen_duration(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    val = callback.data.split(":")[2]
    if val == "custom":
        await state.set_state(AdminStates.kg_custom_duration)
        await callback.message.edit_text(
            "Enter access duration in days (e.g. <code>14</code>) or hours (e.g. <code>12h</code>):",
            parse_mode="HTML",
            reply_markup=admin_back(),
        )
        return
    days = int(val.replace("d", ""))
    await state.update_data(access_days=days, access_hours=0)
    await callback.message.edit_text(
        f"Duration: <b>{days} day(s)</b>\n\nSelect redemption window (last date to redeem):",
        parse_mode="HTML",
        reply_markup=keygen_redeem_window_keyboard(),
    )


@router.message(AdminStates.kg_custom_duration)
async def receive_custom_duration(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = (message.text or "").strip().lower()
    days, hours = 0, 0
    if text.endswith("h"):
        try:
            hours = int(text[:-1])
        except ValueError:
            await message.answer("Invalid. Enter days like <code>14</code> or hours like <code>12h</code>:", parse_mode="HTML")
            return
    elif text.isdigit():
        days = int(text)
    else:
        await message.answer("Invalid. Enter a number of days or hours (e.g. <code>12h</code>):", parse_mode="HTML")
        return
    await state.update_data(access_days=days, access_hours=hours)
    await state.set_state(None)
    label = f"{days}d" if days else f"{hours}h"
    await message.answer(
        f"Duration: <b>{label}</b>\n\nSelect redemption window:",
        parse_mode="HTML",
        reply_markup=keygen_redeem_window_keyboard(),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("adm:krw:"))
async def cb_keygen_redeem_window(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    val = int(callback.data.split(":")[2])
    await state.update_data(redeem_window_days=val)
    await callback.message.edit_text(
        "Max uses per key (how many users can redeem each key)?\n\nEnter a number (e.g. <code>1</code> for single use):",
        parse_mode="HTML",
        reply_markup=admin_back(),
    )
    await state.set_state(AdminStates.kg_max_uses)


@router.message(AdminStates.kg_max_uses)
async def receive_max_uses(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit() or int(text) < 1:
        await message.answer("Please enter a valid number ≥ 1:")
        return
    await state.update_data(max_uses=int(text))
    await state.set_state(AdminStates.kg_note)
    await message.answer(
        "Optional: Enter a note or campaign name for these keys\n(or send <code>-</code> to skip):",
        parse_mode="HTML",
    )


@router.message(AdminStates.kg_note)
async def receive_key_note(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    note = (message.text or "").strip()
    if note == "-":
        note = ""
    await state.update_data(key_note=note)
    data = await state.get_data()

    qty = data.get("key_qty", 1)
    days = data.get("access_days", 1)
    hours = data.get("access_hours", 0)
    redeem_window = data.get("redeem_window_days", 30)
    max_uses = data.get("max_uses", 1)
    note_disp = note or "None"
    duration_label = f"{days}d" if days else f"{hours}h"
    window_label = f"{redeem_window} days" if redeem_window > 0 else "Lifetime"

    summary = (
        f"<b>🔑 Key Generation Summary</b>\n\n"
        f"Quantity: <b>{qty}</b>\n"
        f"Access duration: <b>{duration_label}</b>\n"
        f"Max uses per key: <b>{max_uses}</b>\n"
        f"Redeem window: <b>{window_label}</b>\n"
        f"Note: <b>{note_disp}</b>\n\n"
        f"Confirm?"
    )
    await message.answer(summary, parse_mode="HTML", reply_markup=confirm_keygen_keyboard())


@router.callback_query(lambda c: c.data == "adm:kconfirm")
async def cb_keygen_confirm(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    data = await state.get_data()
    await state.clear()

    qty = data.get("key_qty", 1)
    days = data.get("access_days", 1)
    hours = data.get("access_hours", 0)
    redeem_window = data.get("redeem_window_days", 30)
    max_uses = data.get("max_uses", 1)
    note = data.get("key_note", "")

    await callback.message.edit_text("⏳ Generating keys…")

    keys = await generate_keys(
        count=qty,
        access_duration_days=days,
        access_duration_hours=hours,
        max_uses=max_uses,
        redeem_by_days=redeem_window if redeem_window > 0 else None,
        note=note,
        created_by=callback.from_user.id,
    )

    await log_action(
        callback.from_user.id, "keys_generated",
        f"Generated {qty} key(s), {days}d{hours}h, max_uses={max_uses}, window={redeem_window}d"
    )

    duration_label = f"{days}d" if days else f"{hours}h"
    window_label = f"{redeem_window} days" if redeem_window > 0 else "Lifetime"

    # Show first 10 keys inline, rest via file export
    display_keys = keys[:10]
    more = len(keys) - 10
    key_lines = "\n".join(f"<code>{k}</code>" for k in display_keys)
    extra = f"\n…and {more} more (see exported files below)" if more > 0 else ""

    summary_text = (
        f"<b>✅ Keys Generated!</b>\n\n"
        f"Quantity: <b>{qty}</b>\n"
        f"Access duration: <b>{duration_label}</b>\n"
        f"Max uses: <b>{max_uses}</b>\n"
        f"Redeem window: <b>{window_label}</b>\n\n"
        f"<b>Keys:</b>\n{key_lines}{extra}"
    )
    await callback.message.edit_text(summary_text, parse_mode="HTML", reply_markup=admin_back())

    # Export TXT
    txt_data = export_keys_txt(keys)
    await callback.message.answer_document(
        BufferedInputFile(txt_data, filename=f"keys_{qty}_{duration_label}.txt"),
        caption="📄 Keys – TXT export",
    )

    # Export CSV
    window_str = f"{redeem_window}d" if redeem_window > 0 else "lifetime"
    csv_data = export_keys_csv(keys, days, max_uses, window_str)
    await callback.message.answer_document(
        BufferedInputFile(csv_data, filename=f"keys_{qty}_{duration_label}.csv"),
        caption="📊 Keys – CSV export",
    )


# ══════════════════════════════════════════════════════════════════════════════
# MANAGE KEYS
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:manage_keys")
async def cb_manage_keys(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    counts = await count_keys()
    text = (
        f"<b>🗂 Manage Verification Keys</b>\n\n"
        f"Total: {counts['total']} | Active: {counts['active']} | "
        f"Disabled: {counts['disabled']} | Expired: {counts['expired']}\n\n"
        f"Filter keys:"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=keys_filter_keyboard())


@router.callback_query(lambda c: c.data and c.data.startswith("adm:keys:"))
async def cb_keys_list(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    filter_status = callback.data.split(":")[2]
    keys = await list_keys(filter_status=filter_status, limit=15)
    if not keys:
        await callback.message.edit_text(
            f"No keys found for filter: <b>{filter_status}</b>",
            parse_mode="HTML",
            reply_markup=keys_filter_keyboard(),
        )
        return

    now = datetime.now(timezone.utc)
    lines = [f"<b>🔑 Keys – {filter_status.capitalize()}</b>\n"]
    for vk in keys:
        status = "✅" if vk.is_active else "❌"
        expired = ""
        if vk.redeem_by and vk.redeem_by < now:
            expired = " [EXPIRED]"
        lines.append(
            f"{status} <code>{vk.key_prefix}***</code> | "
            f"{vk.current_uses}/{vk.max_uses} uses | "
            f"{vk.access_duration_days}d{expired}"
        )

    await callback.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=keys_filter_keyboard(),
    )


# ══════════════════════════════════════════════════════════════════════════════
# USER MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:manage_users")
async def cb_manage_users(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    await state.set_state(AdminStates.um_search)
    total = await count_users()
    await callback.message.edit_text(
        f"<b>👥 User Management</b>\n\nTotal users: <b>{total}</b>\n\n"
        f"Enter a Telegram ID or @username to search:",
        parse_mode="HTML",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.um_search)
async def receive_user_search(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    query = (message.text or "").strip()
    users = await search_users(query)
    await state.clear()

    if not users:
        await message.answer("❌ No users found.", reply_markup=admin_back())
        return

    if len(users) == 1:
        u = users[0]
        sub = await get_active_subscription(u.telegram_id)
        sub_text = ""
        if sub:
            sub_text = f"\n✅ Sub expires: {format_expiry(sub)}"
        else:
            sub_text = "\n❌ No active subscription"
        text = (
            f"<b>👤 User Details</b>\n\n"
            f"🆔 ID: <code>{u.telegram_id}</code>\n"
            f"Name: {u.first_name or 'N/A'}\n"
            f"Username: @{u.username or 'none'}\n"
            f"Banned: {'Yes ⛔' if u.is_banned else 'No'}\n"
            f"Joined: {u.created_at.strftime('%d %b %Y') if u.created_at else 'N/A'}"
            f"{sub_text}"
        )
        await message.answer(text, parse_mode="HTML", reply_markup=user_action_keyboard(u.telegram_id))
    else:
        lines = [f"<b>Search results:</b>"]
        for u in users[:10]:
            lines.append(f"• <code>{u.telegram_id}</code> @{u.username or 'none'} – {u.first_name or 'N/A'}")
        lines.append("\nSend an exact ID to view details:")
        await message.answer("\n".join(lines), parse_mode="HTML", reply_markup=admin_back())
        await state.set_state(AdminStates.um_search)


@router.callback_query(lambda c: c.data and c.data.startswith("adm:user:") and c.data.endswith(":info"))
async def cb_user_info(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    target_id = int(callback.data.split(":")[2])
    u = await get_user(target_id)
    if not u:
        await callback.message.edit_text("User not found.", reply_markup=admin_back())
        return
    sub = await get_active_subscription(target_id)
    subs_history = await get_subscription_history(target_id)
    if sub:
        plan_name = sub.plan.name if sub.plan else "Key / Manual Access"
        sub_text = f"✅ Plan: {plan_name} | Expires: {format_expiry(sub)}"
    else:
        sub_text = "❌ No active subscription"
    text = (
        f"<b>👤 User: {u.first_name or 'N/A'}</b>\n\n"
        f"🆔 ID: <code>{u.telegram_id}</code>\n"
        f"Username: @{u.username or 'none'}\n"
        f"Banned: {'⛔ Yes' if u.is_banned else '✅ No'}\n"
        f"Joined: {u.created_at.strftime('%d %b %Y') if u.created_at else 'N/A'}\n"
        f"Last active: {u.last_active.strftime('%d %b %Y %H:%M') if u.last_active else 'N/A'}\n\n"
        f"<b>Subscription:</b> {sub_text}\n"
        f"Total subscriptions: {len(subs_history)}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=user_action_keyboard(target_id))


@router.callback_query(lambda c: c.data and c.data.startswith("adm:user:") and c.data.endswith(":extend"))
async def cb_user_extend(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    target_id = int(callback.data.split(":")[2])
    await state.update_data(target_user_id=target_id)
    await state.set_state(AdminStates.um_extend_days)
    await callback.message.edit_text(
        f"Enter number of days to add for user <code>{target_id}</code>:",
        parse_mode="HTML",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.um_extend_days)
async def receive_extend_days(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit() or int(text) < 1:
        await message.answer("Please enter a valid positive number of days:")
        return
    days = int(text)
    data = await state.get_data()
    target_id = data["target_user_id"]
    await state.clear()

    sub = await extend_subscription(target_id, days, message.from_user.id)
    await log_action(
        message.from_user.id, "subscription_extended",
        f"Extended by {days}d, new expiry: {sub.expires_at.isoformat()}",
        target_user_id=target_id,
    )

    ist_offset = timedelta(hours=5, minutes=30)
    expiry_str = (sub.expires_at + ist_offset).strftime("%d %b %Y, %I:%M %p IST")
    await message.answer(
        f"✅ Extended <code>{target_id}</code> by <b>{days} day(s)</b>.\nNew expiry: <b>{expiry_str}</b>",
        parse_mode="HTML",
        reply_markup=user_action_keyboard(target_id),
    )
    # Notify user
    try:
        await message.bot.send_message(
            target_id,
            f"🎉 Your subscription has been extended by <b>{days} day(s)</b>!\n"
            f"New expiry: <b>{expiry_str}</b>",
            parse_mode="HTML",
        )
    except Exception:
        pass


@router.callback_query(lambda c: c.data and c.data.startswith("adm:user:") and c.data.endswith(":revoke"))
async def cb_user_revoke(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    target_id = int(callback.data.split(":")[2])
    ok = await revoke_subscription(target_id, callback.from_user.id)
    await log_action(callback.from_user.id, "subscription_revoked", target_user_id=target_id)
    result = "✅ Subscription revoked." if ok else "ℹ️ No active subscription to revoke."
    await callback.message.edit_text(
        f"{result}\nUser: <code>{target_id}</code>",
        parse_mode="HTML",
        reply_markup=user_action_keyboard(target_id),
    )
    if ok:
        try:
            await callback.bot.send_message(
                target_id, "⚠️ Your subscription has been revoked by an administrator."
            )
        except Exception:
            pass


@router.callback_query(lambda c: c.data and c.data.startswith("adm:user:") and c.data.endswith(":ban"))
async def cb_user_ban(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    target_id = int(callback.data.split(":")[2])
    await state.update_data(target_user_id=target_id)
    await state.set_state(AdminStates.um_ban_reason)
    await callback.message.edit_text(
        f"Enter ban reason for <code>{target_id}</code> (or <code>-</code> to skip):",
        parse_mode="HTML",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.um_ban_reason)
async def receive_ban_reason(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    reason = (message.text or "").strip()
    if reason == "-":
        reason = ""
    data = await state.get_data()
    target_id = data["target_user_id"]
    await state.clear()
    await ban_user(target_id, reason)
    await log_action(
        message.from_user.id, "user_banned",
        f"Reason: {reason or 'None'}",
        target_user_id=target_id,
    )
    await message.answer(
        f"⛔ User <code>{target_id}</code> banned.",
        parse_mode="HTML",
        reply_markup=user_action_keyboard(target_id),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("adm:user:") and c.data.endswith(":unban"))
async def cb_user_unban(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    target_id = int(callback.data.split(":")[2])
    await unban_user(target_id)
    await log_action(callback.from_user.id, "user_unbanned", target_user_id=target_id)
    await callback.message.edit_text(
        f"✅ User <code>{target_id}</code> unbanned.",
        parse_mode="HTML",
        reply_markup=user_action_keyboard(target_id),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("admin_view_user:"))
async def cb_admin_view_user_shortcut(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    target_id = int(callback.data.split(":")[1])
    u = await get_user(target_id)
    if not u:
        await callback.message.answer("User not found.")
        return
    sub = await get_active_subscription(target_id)
    if sub:
        plan_name = sub.plan.name if sub.plan else "Key / Manual Access"
        sub_text = f"✅ Plan: {plan_name} | {format_expiry(sub)}"
    else:
        sub_text = "❌ No active subscription"
    text = (
        f"<b>👤 User</b>\n\n"
        f"🆔 ID: <code>{u.telegram_id}</code>\n"
        f"Name: {u.first_name or 'N/A'} | @{u.username or 'none'}\n"
        f"Banned: {'⛔ Yes' if u.is_banned else '✅ No'}\n\n"
        f"<b>Subscription:</b> {sub_text}"
    )
    await callback.message.answer(text, parse_mode="HTML", reply_markup=user_action_keyboard(target_id))


# ══════════════════════════════════════════════════════════════════════════════
# SUBSCRIPTION MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:subscriptions")
async def cb_subscriptions(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    plans = await get_all_plans()
    text = "<b>📋 Subscription Plans</b>\n\nSelect a plan to edit:"
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=plans_keyboard(plans))


@router.callback_query(lambda c: c.data and c.data.startswith("adm:plan:") and len(c.data.split(":")) == 3)
async def cb_plan_select(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    plan_id_str = callback.data.split(":")[2]
    if plan_id_str == "new":
        await state.set_state(AdminStates.plan_new_name)
        await callback.message.edit_text(
            "➕ <b>Create New Plan</b>\n\nEnter the plan name:",
            parse_mode="HTML",
            reply_markup=admin_back(),
        )
        return
    plan = await get_plan(int(plan_id_str))
    if not plan:
        await callback.message.edit_text("Plan not found.", reply_markup=admin_back())
        return
    text = (
        f"<b>Plan: {plan.name}</b>\n"
        f"Price: ₹{plan.price}\n"
        f"Duration: {plan.duration_days} day(s)\n"
        f"Status: {'✅ Active' if plan.is_active else '❌ Inactive'}\n"
        f"Description: {plan.description or 'N/A'}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=plan_edit_keyboard(plan.id))


@router.callback_query(lambda c: c.data and c.data.startswith("adm:plan:") and c.data.endswith(":toggle"))
async def cb_plan_toggle(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    plan_id = int(callback.data.split(":")[2])
    plan = await get_plan(plan_id)
    if not plan:
        await callback.message.edit_text("Plan not found.", reply_markup=admin_back())
        return
    new_status = not plan.is_active
    await update_plan(plan_id, is_active=new_status)
    await log_action(
        callback.from_user.id, "plan_toggled",
        f"Plan {plan.name} set active={new_status}"
    )
    plans = await get_all_plans()
    await callback.message.edit_text(
        f"Plan '{plan.name}' is now {'✅ Active' if new_status else '❌ Inactive'}.",
        reply_markup=plans_keyboard(plans),
    )


# ── New plan creation – 3-step FSM ────────────────────────────────────────────

@router.message(AdminStates.plan_new_name)
async def receive_new_plan_name(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    name = (message.text or "").strip()
    if not name:
        await message.answer("Plan name cannot be empty. Try again:")
        return
    await state.update_data(new_plan_name=name)
    await state.set_state(AdminStates.plan_new_price)
    await message.answer(
        f"Plan name: <b>{name}</b>\n\nEnter the price in ₹ (whole number):",
        parse_mode="HTML",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.plan_new_price)
async def receive_new_plan_price(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit() or int(text) < 1:
        await message.answer("Please enter a valid price (whole number, e.g. <code>99</code>):", parse_mode="HTML")
        return
    await state.update_data(new_plan_price=int(text))
    await state.set_state(AdminStates.plan_new_duration)
    await message.answer(
        f"Price: <b>₹{text}</b>\n\nEnter the duration in days:",
        parse_mode="HTML",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.plan_new_duration)
async def receive_new_plan_duration(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit() or int(text) < 1:
        await message.answer("Please enter a valid number of days:")
        return
    data = await state.get_data()
    await state.clear()
    new_plan = await create_plan(
        name=data["new_plan_name"],
        price=data["new_plan_price"],
        duration_days=int(text),
    )
    await log_action(
        message.from_user.id, "plan_created",
        f"Created plan '{new_plan.name}' ₹{new_plan.price} {new_plan.duration_days}d",
    )
    plans = await get_all_plans()
    await message.answer(
        f"✅ Plan created!\n\n"
        f"Name: <b>{new_plan.name}</b>\n"
        f"Price: <b>₹{new_plan.price}</b>\n"
        f"Duration: <b>{new_plan.duration_days} day(s)</b>",
        parse_mode="HTML",
        reply_markup=plans_keyboard(plans),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("adm:plan:") and c.data.endswith(":price"))
async def cb_plan_edit_price(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    plan_id = int(callback.data.split(":")[2])
    await state.update_data(editing_plan_id=plan_id, editing_field="price")
    await state.set_state(AdminStates.plan_edit_price)
    await callback.message.edit_text(
        "Enter new price in ₹ (whole number):", reply_markup=admin_back()
    )


@router.message(AdminStates.plan_edit_price)
async def receive_plan_price(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("Please enter a valid whole number:")
        return
    data = await state.get_data()
    plan_id = data["editing_plan_id"]
    await update_plan(plan_id, price=int(text))
    await log_action(message.from_user.id, "plan_price_updated", f"Plan {plan_id} price set to ₹{text}")
    await state.clear()
    await message.answer(f"✅ Price updated to ₹{text}.", reply_markup=admin_back())


@router.callback_query(lambda c: c.data and c.data.startswith("adm:plan:") and c.data.endswith(":duration"))
async def cb_plan_edit_duration(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    plan_id = int(callback.data.split(":")[2])
    await state.update_data(editing_plan_id=plan_id)
    await state.set_state(AdminStates.plan_edit_duration)
    await callback.message.edit_text(
        "Enter new duration in days:", reply_markup=admin_back()
    )


@router.message(AdminStates.plan_edit_duration)
async def receive_plan_duration(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit() or int(text) < 1:
        await message.answer("Please enter a valid positive number of days:")
        return
    data = await state.get_data()
    plan_id = data["editing_plan_id"]
    await update_plan(plan_id, duration_days=int(text))
    await log_action(message.from_user.id, "plan_duration_updated", f"Plan {plan_id} duration={text}d")
    await state.clear()
    await message.answer(f"✅ Duration updated to {text} day(s).", reply_markup=admin_back())


@router.callback_query(lambda c: c.data and c.data.startswith("adm:plan:") and c.data.endswith(":name"))
async def cb_plan_edit_name(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    plan_id = int(callback.data.split(":")[2])
    await state.update_data(editing_plan_id=plan_id)
    await state.set_state(AdminStates.plan_edit_name)
    await callback.message.edit_text("Enter new plan name:", reply_markup=admin_back())


@router.message(AdminStates.plan_edit_name)
async def receive_plan_name(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    name = (message.text or "").strip()
    if not name:
        await message.answer("Name cannot be empty:")
        return
    data = await state.get_data()
    plan_id = data["editing_plan_id"]
    await update_plan(plan_id, name=name)
    await log_action(message.from_user.id, "plan_name_updated", f"Plan {plan_id} name='{name}'")
    await state.clear()
    await message.answer(f"✅ Plan name updated to '{name}'.", reply_markup=admin_back())


# ══════════════════════════════════════════════════════════════════════════════
# PAYMENT MANAGEMENT
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:payments")
async def cb_payments(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    pay = await payment_stats()
    text = (
        f"<b>💳 Payment Management</b>\n\n"
        f"⏳ Pending: {pay.get('pending', 0)}\n"
        f"✅ Successful: {pay.get('successful', 0)}\n"
        f"❌ Failed: {pay.get('failed', 0)}\n"
        f"🚫 Rejected: {pay.get('rejected', 0)}\n"
        f"💰 Total Revenue: ₹{pay.get('total_revenue', 0)}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=payment_management_keyboard())


@router.callback_query(lambda c: c.data == "adm:pay:pending")
async def cb_pending_payments(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    payments = await get_pending_manual_payments()
    if not payments:
        await callback.message.edit_text(
            "✅ No pending UPI payments.",
            reply_markup=payment_management_keyboard(),
        )
        return
    for pay in payments[:5]:
        u = await get_user(pay.telegram_user_id)
        username = f"@{u.username}" if u and u.username else "No username"
        plan = await get_plan(pay.plan_id) if pay.plan_id else None
        plan_name = plan.name if plan else "Unknown"
        text = (
            f"<b>⏳ Pending Payment #{pay.id}</b>\n\n"
            f"👤 User: {u.first_name if u else 'N/A'} ({username})\n"
            f"🆔 TG ID: <code>{pay.telegram_user_id}</code>\n"
            f"📋 Plan: {plan_name}\n"
            f"💰 Amount: ₹{pay.amount}\n"
            f"🔖 UTR: <code>{pay.utr_reference}</code>\n"
            f"🕐 Submitted: {pay.created_at.strftime('%d %b %Y %H:%M UTC') if pay.created_at else 'N/A'}"
        )
        await callback.message.answer(
            text, parse_mode="HTML", reply_markup=payment_action_keyboard(pay.id)
        )
    await callback.message.edit_text(
        f"Showing {min(len(payments), 5)} pending payment(s):",
        reply_markup=payment_management_keyboard(),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("admin_approve_payment:"))
async def cb_approve_payment(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    payment_id = int(callback.data.split(":")[1])
    payment = await approve_manual_payment(payment_id, callback.from_user.id)
    if not payment:
        await callback.message.edit_text("Payment not found.", reply_markup=admin_back())
        return

    plan = await get_plan(payment.plan_id) if payment.plan_id else None
    if plan:
        from services.subscription_service import activate_subscription
        sub = await activate_subscription(
            telegram_user_id=payment.telegram_user_id,
            plan_id=plan.id,
            source=SubscriptionSource.payment,
            duration_days=plan.duration_days,
        )
        expiry_str = format_expiry(sub)
        from bot.handlers.admin_notification import notify_user_payment_approved
        await notify_user_payment_approved(callback.bot, payment.telegram_user_id, plan.name, expiry_str)

    await log_action(
        callback.from_user.id, "payment_approved",
        f"Payment #{payment_id}, user={payment.telegram_user_id}",
        target_user_id=payment.telegram_user_id,
    )
    await callback.message.edit_text(
        f"✅ Payment #{payment_id} approved. Subscription activated.",
        reply_markup=admin_back(),
    )


@router.callback_query(lambda c: c.data and c.data.startswith("admin_reject_payment:"))
async def cb_reject_payment_start(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    payment_id = int(callback.data.split(":")[1])
    await state.update_data(rejecting_payment_id=payment_id)
    await state.set_state(AdminStates.pay_reject_reason)
    await callback.message.answer(
        f"Enter rejection reason for payment #{payment_id} (or <code>-</code> to skip):",
        parse_mode="HTML",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.pay_reject_reason)
async def receive_reject_reason(message: Message, state: FSMContext) -> None:
    if not await require_admin(message):
        return
    reason = (message.text or "").strip()
    if reason == "-":
        reason = ""
    data = await state.get_data()
    payment_id = data["rejecting_payment_id"]
    await state.clear()

    payment = await reject_manual_payment(payment_id, message.from_user.id, reason)
    if not payment:
        await message.answer("Payment not found.", reply_markup=admin_back())
        return

    from bot.handlers.admin_notification import notify_user_payment_rejected
    await notify_user_payment_rejected(message.bot, payment.telegram_user_id, reason)
    await log_action(
        message.from_user.id, "payment_rejected",
        f"Payment #{payment_id}, reason: {reason or 'None'}",
        target_user_id=payment.telegram_user_id,
    )
    await message.answer(f"❌ Payment #{payment_id} rejected.", reply_markup=admin_back())


@router.callback_query(lambda c: c.data and c.data.startswith("adm:pay:") and c.data != "adm:pay:pending")
async def cb_payments_by_status(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    status_str = callback.data.split(":")[2]
    status_map = {
        "successful": PaymentStatus.successful,
        "failed": PaymentStatus.failed,
        "rejected": PaymentStatus.rejected,
    }
    if status_str == "stats":
        pay = await payment_stats()
        text = (
            f"<b>💳 Payment Stats</b>\n\n"
            f"⏳ Pending: {pay.get('pending', 0)}\n"
            f"✅ Successful: {pay.get('successful', 0)}\n"
            f"❌ Failed: {pay.get('failed', 0)}\n"
            f"🚫 Rejected: {pay.get('rejected', 0)}\n"
            f"💰 Total Revenue: ₹{pay.get('total_revenue', 0)}"
        )
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=payment_management_keyboard())
        return

    status = status_map.get(status_str)
    if not status:
        return
    payments = await get_payments_by_status(status, limit=10)
    if not payments:
        await callback.message.edit_text(
            f"No {status_str} payments.", reply_markup=payment_management_keyboard()
        )
        return
    lines = [f"<b>💳 {status_str.capitalize()} Payments (last 10):</b>\n"]
    for p in payments:
        gateway = p.gateway.value if p.gateway else "N/A"
        lines.append(
            f"#{p.id} | User {p.telegram_user_id} | ₹{p.amount} | {gateway} | "
            f"{p.created_at.strftime('%d %b %Y') if p.created_at else 'N/A'}"
        )
    await callback.message.edit_text(
        "\n".join(lines), parse_mode="HTML", reply_markup=payment_management_keyboard()
    )


# ══════════════════════════════════════════════════════════════════════════════
# DOWNLOAD STATS & HISTORY
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:dl_stats")
async def cb_dl_stats(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    dl = await download_stats()
    text = (
        f"<b>📈 Download Statistics</b>\n\n"
        f"Total: {dl['total']}\n"
        f"✅ Completed: {dl['completed']}\n"
        f"❌ Failed: {dl['failed']}\n"
        f"In progress: {dl['total'] - dl['completed'] - dl['failed']}"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=admin_back())


@router.callback_query(lambda c: c.data == "adm:dl_history")
async def cb_dl_history(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    downloads = await get_all_downloads(limit=10)
    if not downloads:
        await callback.message.edit_text("No downloads recorded yet.", reply_markup=admin_back())
        return
    lines = ["<b>📥 Recent Downloads (last 10):</b>\n"]
    for dl in downloads:
        icon = {"completed": "✅", "failed": "❌", "queued": "⏳", "downloading": "⬇️", "uploading": "📤", "cancelled": "🚫"}.get(dl.status.value, "❓")
        name = dl.file_name or "unknown"
        lines.append(f"{icon} User {dl.telegram_user_id} | {dl.provider} | {name[:30]}")
    await callback.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=admin_back())


# ══════════════════════════════════════════════════════════════════════════════
# MANAGE ADMINS
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:manage_admins")
async def cb_manage_admins(callback: CallbackQuery) -> None:
    if not await require_owner(callback):
        return
    await callback.answer()
    await callback.message.edit_text(
        "<b>🛡 Manage Admins</b>", parse_mode="HTML", reply_markup=manage_admins_keyboard()
    )


@router.callback_query(lambda c: c.data == "adm:admin:list")
async def cb_admin_list(callback: CallbackQuery) -> None:
    if not await require_owner(callback):
        return
    await callback.answer()
    admins = await list_admins()
    lines = [f"<b>🛡 Active Admins ({len(admins)}):</b>\n"]
    for a in admins:
        lines.append(f"• <code>{a.telegram_id}</code> @{a.username or 'none'} – {a.role.value}")
    # Add owners from env
    lines.append(f"\n<b>Owners (env):</b>")
    for oid in config.OWNER_TELEGRAM_IDS:
        lines.append(f"• <code>{oid}</code> (configured owner)")
    await callback.message.edit_text("\n".join(lines), parse_mode="HTML", reply_markup=manage_admins_keyboard())


@router.callback_query(lambda c: c.data == "adm:admin:add")
async def cb_admin_add(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_owner(callback):
        return
    await callback.answer()
    await state.set_state(AdminStates.adm_add_id)
    await callback.message.edit_text(
        "Enter Telegram ID of the new admin (numbers only):",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.adm_add_id)
async def receive_new_admin_id(message: Message, state: FSMContext) -> None:
    if not await require_owner(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("Please enter a valid numeric Telegram ID:")
        return
    target_id = int(text)
    await state.clear()
    ok, msg = await add_admin(target_id, "admin", message.from_user.id)
    await log_action(message.from_user.id, "admin_added", f"Added {target_id}", target_user_id=target_id)
    await message.answer(f"{'✅' if ok else '❌'} {msg}", reply_markup=manage_admins_keyboard())


@router.callback_query(lambda c: c.data == "adm:admin:remove")
async def cb_admin_remove(callback: CallbackQuery, state: FSMContext) -> None:
    if not await require_owner(callback):
        return
    await callback.answer()
    await state.set_state(AdminStates.adm_remove_id)
    await callback.message.edit_text(
        "Enter Telegram ID of the admin to remove:",
        reply_markup=admin_back(),
    )


@router.message(AdminStates.adm_remove_id)
async def receive_remove_admin_id(message: Message, state: FSMContext) -> None:
    if not await require_owner(message):
        return
    text = (message.text or "").strip()
    if not text.isdigit():
        await message.answer("Please enter a valid numeric Telegram ID:")
        return
    target_id = int(text)
    await state.clear()
    ok, msg = await remove_admin(target_id, message.from_user.id)
    await log_action(message.from_user.id, "admin_removed", f"Removed {target_id}", target_user_id=target_id)
    await message.answer(f"{'✅' if ok else '❌'} {msg}", reply_markup=manage_admins_keyboard())


# ══════════════════════════════════════════════════════════════════════════════
# BOT SETTINGS
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:settings")
async def cb_settings(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    renewal = await get_setting("renewal_mode", "after_expiry")
    maintenance = await get_setting("maintenance_mode", "false")
    text = (
        f"<b>⚙️ Bot Settings</b>\n\n"
        f"🔄 Renewal mode: <b>{renewal}</b>\n"
        f"🔧 Maintenance: <b>{maintenance}</b>"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=bot_settings_keyboard())


@router.callback_query(lambda c: c.data == "adm:settings:plans")
async def cb_settings_plans(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    plans = await get_all_plans()
    await callback.message.edit_text(
        "<b>📋 Subscription Plans</b>",
        parse_mode="HTML",
        reply_markup=plans_keyboard(plans),
    )


@router.callback_query(lambda c: c.data == "adm:settings:renewal")
async def cb_settings_renewal(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    current = await get_setting("renewal_mode", "after_expiry")
    new_mode = "immediately" if current == "after_expiry" else "after_expiry"
    await set_setting("renewal_mode", new_mode)
    await log_action(callback.from_user.id, "setting_changed", f"renewal_mode={new_mode}")
    await callback.message.edit_text(
        f"✅ Renewal mode set to <b>{new_mode}</b>.",
        parse_mode="HTML",
        reply_markup=bot_settings_keyboard(),
    )


@router.callback_query(lambda c: c.data == "adm:settings:maintenance")
async def cb_settings_maintenance(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    current = await get_setting("maintenance_mode", "false")
    new_val = "false" if current == "true" else "true"
    await set_setting("maintenance_mode", new_val)
    await log_action(callback.from_user.id, "setting_changed", f"maintenance_mode={new_val}")
    status = "🔧 ON (bot is in maintenance mode)" if new_val == "true" else "✅ OFF (bot is live)"
    await callback.message.edit_text(
        f"Maintenance mode: <b>{status}</b>",
        parse_mode="HTML",
        reply_markup=bot_settings_keyboard(),
    )


# ══════════════════════════════════════════════════════════════════════════════
# ACTIVITY LOGS
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:logs")
async def cb_logs(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    logs = await get_recent_logs(20)
    if not logs:
        await callback.message.edit_text("No activity logs yet.", reply_markup=admin_back())
        return
    lines = ["<b>📝 Recent Admin Activity (last 20):</b>\n"]
    for entry in logs:
        ts = entry.created_at.strftime("%d %b %H:%M") if entry.created_at else "N/A"
        target = f" → {entry.target_user_id}" if entry.target_user_id else ""
        lines.append(f"[{ts}] <code>{entry.admin_telegram_id}</code> | {entry.action}{target}")
    await callback.message.edit_text(
        "\n".join(lines), parse_mode="HTML", reply_markup=admin_back()
    )


# ══════════════════════════════════════════════════════════════════════════════
# USER MODE & CLOSE
# ══════════════════════════════════════════════════════════════════════════════

@router.callback_query(lambda c: c.data == "adm:user_mode")
async def cb_user_mode(callback: CallbackQuery) -> None:
    if not await require_admin(callback):
        return
    await callback.answer()
    from services.subscription_service import get_active_plans, has_active_subscription, get_active_subscription
    from bot.keyboards.user_keyboards import welcome_keyboard, active_subscription_keyboard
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
            f"⏰ Expires: <b>{expiry_str}</b>\n\n"
            f"Send a TeraBox or TeraShare link to download.\n\n"
            f"<i>Use /admin to return to admin panel.</i>"
        )
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=active_subscription_keyboard())
    else:
        text = (
            f"👋 <b>Welcome to {config.BOT_NAME}!</b>\n\n"
            f"Choose a subscription plan to continue.\n\n"
            f"<i>Use /admin to return to admin panel.</i>"
        )
        await callback.message.edit_text(text, parse_mode="HTML", reply_markup=welcome_keyboard(plans))


@router.callback_query(lambda c: c.data == "adm:close")
async def cb_close(callback: CallbackQuery) -> None:
    await callback.answer("Admin menu closed.")
    await callback.message.delete()
