"""
TerraFetch – Payment flow handlers (Razorpay + Manual UPI).
"""
from __future__ import annotations

from aiogram import Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery

import config
from services.payment_service import (
    create_razorpay_order,
    create_upi_payment_request,
    verify_razorpay_payment,
)
from services.subscription_service import get_plan, activate_subscription, get_active_plans
from database.models import SubscriptionSource
from bot.keyboards.user_keyboards import (
    plan_purchase_keyboard,
    upi_payment_keyboard,
    back_to_start_keyboard,
    cancel_keyboard,
)
from utils.validators import is_valid_utr
from utils.logger import get_logger

log = get_logger(__name__)
router = Router()


class PaymentStates(StatesGroup):
    waiting_utr = State()
    waiting_razorpay_confirm = State()


# ── Plan selection ────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("buy_plan:"))
async def cb_buy_plan(callback: CallbackQuery) -> None:
    await callback.answer()
    plan_id = int(callback.data.split(":")[1])
    plan = await get_plan(plan_id)
    if not plan or not plan.is_active:
        await callback.message.edit_text("❌ This plan is no longer available.", reply_markup=back_to_start_keyboard())
        return

    text = (
        f"<b>📋 {plan.name}</b>\n\n"
        f"💰 Price: <b>₹{plan.price}</b>\n"
        f"⏱ Duration: <b>{plan.duration_days} day(s)</b>\n\n"
        f"Choose your payment method:"
    )
    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=plan_purchase_keyboard(plan))


# ── Razorpay ──────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("pay_razorpay:"))
async def cb_pay_razorpay(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    plan_id = int(callback.data.split(":")[1])
    plan = await get_plan(plan_id)
    if not plan:
        await callback.message.edit_text("❌ Plan not found.", reply_markup=back_to_start_keyboard())
        return

    if not config.RAZORPAY_ENABLED:
        await callback.message.edit_text(
            "⚠️ <b>Razorpay is not configured.</b>\n\n"
            "The administrator has not set up Razorpay payments yet.\n"
            "Please use the UPI Manual payment option or contact support.",
            parse_mode="HTML",
            reply_markup=back_to_start_keyboard(),
        )
        return

    try:
        order = await create_razorpay_order(callback.from_user.id, plan)
    except RuntimeError as e:
        await callback.message.edit_text(f"❌ Payment setup failed: {e}", reply_markup=back_to_start_keyboard())
        return

    # In a real integration you would open Razorpay Checkout via a web link or mini-app.
    # For Telegram bots (no web context), we provide the payment link approach.
    # Razorpay Payment Links API creates a hosted payment page.
    text = (
        f"<b>💳 Razorpay Payment</b>\n\n"
        f"Plan: <b>{plan.name}</b>\n"
        f"Amount: <b>₹{plan.price}</b>\n"
        f"Order ID: <code>{order['order_id']}</code>\n\n"
        f"<b>To complete payment:</b>\n"
        f"1. Note your Order ID above.\n"
        f"2. Visit: https://rzp.io (or use the Razorpay app)\n"
        f"3. After payment, send your Payment ID here.\n\n"
        f"Or switch to UPI manual payment below."
    )
    await state.update_data(plan_id=plan_id, order_id=order["order_id"])
    await state.set_state(PaymentStates.waiting_razorpay_confirm)
    await callback.message.edit_text(
        text,
        parse_mode="HTML",
        reply_markup=back_to_start_keyboard(),
    )


@router.message(PaymentStates.waiting_razorpay_confirm)
async def receive_razorpay_payment_id(message: Message, state: FSMContext) -> None:
    # In production this is handled via webhook; here we validate the payment ID format
    payment_input = message.text.strip() if message.text else ""
    data = await state.get_data()
    order_id = data.get("order_id", "")

    if not payment_input.startswith("pay_"):
        await message.answer(
            "❌ Invalid Razorpay Payment ID. It should start with 'pay_'.\n"
            "Please check and try again, or use /start to restart.",
            reply_markup=cancel_keyboard(),
        )
        return

    await message.answer("⏳ Verifying payment…")

    # Note: without the client-side signature we cannot do full verification here.
    # Full verification happens via webhook (see payments/razorpay.py).
    # This manual path is a fallback; we inform the user.
    await state.clear()
    await message.answer(
        "⚠️ <b>Manual Razorpay verification is not available.</b>\n\n"
        "Payment verification is handled automatically via webhook.\n"
        "If your payment was successful, your subscription will activate shortly.\n\n"
        "If it doesn't activate within 5 minutes, contact support: @"
        + config.SUPPORT_USERNAME,
        parse_mode="HTML",
        reply_markup=back_to_start_keyboard(),
    )


# ── Manual UPI ────────────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("pay_upi:"))
async def cb_pay_upi(callback: CallbackQuery) -> None:
    await callback.answer()
    plan_id = int(callback.data.split(":")[1])
    plan = await get_plan(plan_id)
    if not plan:
        await callback.message.edit_text("❌ Plan not found.", reply_markup=back_to_start_keyboard())
        return

    if not config.UPI_ENABLED:
        await callback.message.edit_text(
            "⚠️ <b>Manual UPI payments are not configured.</b>\n\n"
            "Contact support: @" + config.SUPPORT_USERNAME,
            parse_mode="HTML",
            reply_markup=back_to_start_keyboard(),
        )
        return

    text = (
        f"<b>📱 Pay via UPI</b>\n\n"
        f"Plan: <b>{plan.name}</b>\n"
        f"Amount: <b>₹{plan.price}</b>\n\n"
        f"UPI ID: <code>{config.UPI_ID}</code>\n\n"
        f"<b>Steps:</b>\n"
        f"1. Send ₹{plan.price} to the UPI ID above.\n"
        f"2. Note your UTR/Transaction reference number.\n"
        f"3. Click <b>I've Paid – Submit UTR</b> and enter the reference.\n\n"
        f"⚠️ <i>Subscriptions are activated only after admin verification. "
        f"Do not share screenshots – only UTR numbers are accepted.</i>"
    )
    # Send QR image if configured
    if config.UPI_QR_PATH:
        try:
            from pathlib import Path
            from aiogram.types import FSInputFile
            qr_file = FSInputFile(config.UPI_QR_PATH)
            await callback.message.answer_photo(
                qr_file,
                caption=text,
                parse_mode="HTML",
                reply_markup=upi_payment_keyboard(plan),
            )
            await callback.message.delete()
            return
        except Exception as e:
            log.warning(f"Could not send UPI QR image: {e}")

    await callback.message.edit_text(text, parse_mode="HTML", reply_markup=upi_payment_keyboard(plan))


@router.callback_query(lambda c: c.data and c.data.startswith("submit_utr:"))
async def cb_submit_utr(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    plan_id = int(callback.data.split(":")[1])
    plan = await get_plan(plan_id)
    if not plan:
        await callback.message.edit_text("❌ Plan not found.", reply_markup=back_to_start_keyboard())
        return
    await state.update_data(plan_id=plan_id)
    await state.set_state(PaymentStates.waiting_utr)
    await callback.message.edit_text(
        f"<b>Enter your UTR/Transaction Reference Number</b>\n\n"
        f"This is the 12–22 character reference from your bank/UPI app.\n"
        f"Example: <code>317812345678</code>",
        parse_mode="HTML",
        reply_markup=cancel_keyboard(),
    )


@router.message(PaymentStates.waiting_utr)
async def receive_utr(message: Message, state: FSMContext) -> None:
    utr = message.text.strip() if message.text else ""
    if not is_valid_utr(utr):
        await message.answer(
            "❌ Invalid UTR. It should be 12–22 alphanumeric characters.\nPlease try again:",
            reply_markup=cancel_keyboard(),
        )
        return

    data = await state.get_data()
    plan_id = data.get("plan_id")
    plan = await get_plan(plan_id)
    if not plan:
        await state.clear()
        await message.answer("❌ Plan not found. Please restart.", reply_markup=back_to_start_keyboard())
        return

    payment = await create_upi_payment_request(message.from_user.id, plan, utr)
    await state.clear()

    await message.answer(
        f"✅ <b>UTR Submitted Successfully!</b>\n\n"
        f"📋 Plan: <b>{plan.name}</b>\n"
        f"💰 Amount: <b>₹{plan.price}</b>\n"
        f"🔖 UTR: <code>{utr}</code>\n"
        f"🆔 Payment ID: <code>{payment.id}</code>\n\n"
        f"⏳ An admin will verify your payment shortly.\n"
        f"You'll receive a notification once your subscription is activated.\n\n"
        f"Support: @{config.SUPPORT_USERNAME}",
        parse_mode="HTML",
        reply_markup=back_to_start_keyboard(),
    )

    # Notify admins about pending payment
    from bot.handlers.admin_notification import notify_admins_new_payment
    await notify_admins_new_payment(message.bot, payment, plan, message.from_user)
