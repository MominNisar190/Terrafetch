"""
TerraFetch – Razorpay webhook endpoint (aiohttp web handler).
Used when running in webhook mode.
"""
from __future__ import annotations

import json

from aiohttp import web

import config
from services.payment_service import handle_razorpay_webhook, get_payments_by_status
from services.subscription_service import activate_subscription, get_plan
from database.models import PaymentStatus, SubscriptionSource
from utils.logger import get_logger

log = get_logger(__name__)


async def razorpay_webhook_handler(request: web.Request) -> web.Response:
    """
    POST /razorpay_webhook
    Receives and processes Razorpay webhook events.
    """
    if not config.RAZORPAY_ENABLED:
        return web.Response(status=503, text="Razorpay not configured")

    signature = request.headers.get("X-Razorpay-Signature", "")
    raw_body = await request.read()

    try:
        payload = json.loads(raw_body)
    except json.JSONDecodeError:
        log.warning("Razorpay webhook: invalid JSON body")
        return web.Response(status=400, text="Invalid JSON")

    ok = await handle_razorpay_webhook(payload, raw_body, signature)
    if not ok:
        return web.Response(status=400, text="Verification failed")

    # If payment captured, activate subscription
    event = payload.get("event")
    if event == "payment.captured":
        order_id = (
            payload.get("payload", {})
            .get("payment", {})
            .get("entity", {})
            .get("order_id")
        )
        if order_id:
            await _activate_from_order(order_id, request.app.get("bot"))

    return web.Response(status=200, text="OK")


async def _activate_from_order(order_id: str, bot) -> None:
    """Find payment by order_id and activate the corresponding subscription."""
    from database.database import get_session
    from database.models import Payment
    from sqlalchemy import select

    async with get_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.gateway_order_id == order_id)
        )
        payment = result.scalar_one_or_none()

    if not payment or payment.status != PaymentStatus.successful:
        return

    plan = await get_plan(payment.plan_id) if payment.plan_id else None
    if not plan:
        log.warning(f"Webhook: No plan found for payment {payment.id}")
        return

    sub = await activate_subscription(
        telegram_user_id=payment.telegram_user_id,
        plan_id=plan.id,
        source=SubscriptionSource.payment,
        duration_days=plan.duration_days,
    )

    # Notify user
    if bot:
        from services.subscription_service import format_expiry
        expiry_str = format_expiry(sub)
        try:
            await bot.send_message(
                payment.telegram_user_id,
                f"🎉 <b>Payment Successful!</b>\n\n"
                f"Your <b>{plan.name}</b> subscription is now active.\n"
                f"⏰ Expires: <b>{expiry_str}</b>\n\n"
                f"Send a TeraBox or TeraShare link to start downloading!",
                parse_mode="HTML",
            )
        except Exception as e:
            log.warning(f"Could not notify user {payment.telegram_user_id}: {e}")

    log.info(f"Webhook: subscription activated for user {payment.telegram_user_id}")
