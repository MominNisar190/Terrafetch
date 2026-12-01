"""
TerraFetch – Payment service.
Handles Razorpay order creation/verification and manual UPI flow.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, and_

from database.database import get_session
from database.models import Payment, PaymentStatus, PaymentGateway, Plan
from utils.logger import get_logger

log = get_logger(__name__)


# ── Razorpay helpers ─────────────────────────────────────────────────────────

async def create_razorpay_order(
    telegram_user_id: int,
    plan: Plan,
) -> dict:
    """
    Create a Razorpay order and a pending payment record.
    Returns {"order_id": ..., "amount": ..., "currency": "INR", "payment_db_id": ...}
    """
    import config
    if not config.RAZORPAY_ENABLED:
        raise RuntimeError(
            "Razorpay is not configured. Set RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET in .env"
        )

    import razorpay  # type: ignore
    client = razorpay.Client(auth=(config.RAZORPAY_KEY_ID, config.RAZORPAY_KEY_SECRET))

    amount_paise = plan.price * 100  # Razorpay uses smallest currency unit
    order_data = client.order.create(
        {
            "amount": amount_paise,
            "currency": "INR",
            "payment_capture": 1,
            "notes": {
                "telegram_user_id": str(telegram_user_id),
                "plan_id": str(plan.id),
                "plan_name": plan.name,
            },
        }
    )

    order_id = order_data["id"]

    async with get_session() as session:
        payment = Payment(
            telegram_user_id=telegram_user_id,
            plan_id=plan.id,
            amount=plan.price,
            gateway=PaymentGateway.razorpay,
            gateway_order_id=order_id,
            status=PaymentStatus.pending,
        )
        session.add(payment)
        await session.flush()
        payment_db_id = payment.id

    log.info(f"Razorpay order created: {order_id} for user {telegram_user_id}, ₹{plan.price}")
    return {
        "order_id": order_id,
        "amount": plan.price,
        "currency": "INR",
        "payment_db_id": payment_db_id,
    }


async def verify_razorpay_payment(
    order_id: str,
    payment_id: str,
    signature: str,
) -> tuple[bool, Optional[Payment]]:
    """
    Verify payment signature and mark payment successful.
    Returns (verified, payment_row).
    """
    import config
    from utils.security import verify_razorpay_signature

    if not config.RAZORPAY_ENABLED:
        return False, None

    ok = verify_razorpay_signature(order_id, payment_id, signature, config.RAZORPAY_KEY_SECRET)
    if not ok:
        log.warning(f"Razorpay signature verification FAILED for order {order_id}")
        return False, None

    async with get_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.gateway_order_id == order_id)
        )
        payment = result.scalar_one_or_none()
        if not payment:
            log.error(f"No payment record found for order_id={order_id}")
            return False, None

        payment.gateway_payment_id = payment_id
        payment.status = PaymentStatus.successful
        payment.verified_at = datetime.now(timezone.utc)

    log.info(f"Payment verified: order={order_id}, payment={payment_id}, user={payment.telegram_user_id}")
    return True, payment


async def handle_razorpay_webhook(payload: dict, raw_body: bytes, signature: str) -> bool:
    """
    Process Razorpay webhook. Returns True if handled successfully.
    Only handles payment.captured event.
    """
    import config
    from utils.security import verify_razorpay_webhook_signature

    if not verify_razorpay_webhook_signature(raw_body, signature, config.RAZORPAY_WEBHOOK_SECRET):
        log.warning("Webhook signature verification failed.")
        return False

    event = payload.get("event")
    if event != "payment.captured":
        return True  # Acknowledge but don't act

    payment_entity = payload.get("payload", {}).get("payment", {}).get("entity", {})
    order_id = payment_entity.get("order_id")
    payment_id = payment_entity.get("id")

    if not order_id or not payment_id:
        return False

    async with get_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.gateway_order_id == order_id)
        )
        payment = result.scalar_one_or_none()
        if not payment:
            return False
        if payment.status == PaymentStatus.successful:
            return True  # Already processed

        payment.gateway_payment_id = payment_id
        payment.status = PaymentStatus.successful
        payment.verified_at = datetime.now(timezone.utc)

    log.info(f"Webhook: payment captured order={order_id}, user={payment.telegram_user_id}")
    return True


# ── Manual UPI helpers ────────────────────────────────────────────────────────

async def create_upi_payment_request(
    telegram_user_id: int,
    plan: Plan,
    utr_reference: str,
) -> Payment:
    """Record a manual UPI payment pending admin approval."""
    async with get_session() as session:
        payment = Payment(
            telegram_user_id=telegram_user_id,
            plan_id=plan.id,
            amount=plan.price,
            gateway=PaymentGateway.upi_manual,
            utr_reference=utr_reference.strip(),
            status=PaymentStatus.pending,
        )
        session.add(payment)
        await session.flush()
        log.info(f"Manual UPI payment submitted: user={telegram_user_id}, UTR={utr_reference}, ₹{plan.price}")
        return payment


async def approve_manual_payment(
    payment_id: int,
    admin_telegram_id: int,
) -> Optional[Payment]:
    async with get_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.id == payment_id)
        )
        payment = result.scalar_one_or_none()
        if not payment:
            return None
        if payment.status != PaymentStatus.pending:
            return payment  # Already handled

        payment.status = PaymentStatus.successful
        payment.verified_at = datetime.now(timezone.utc)
        payment.reviewed_by = admin_telegram_id

    log.info(f"Admin {admin_telegram_id} approved payment id={payment_id}")
    return payment


async def reject_manual_payment(
    payment_id: int,
    admin_telegram_id: int,
    reason: str = "",
) -> Optional[Payment]:
    async with get_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.id == payment_id)
        )
        payment = result.scalar_one_or_none()
        if not payment:
            return None

        payment.status = PaymentStatus.rejected
        payment.failure_reason = reason
        payment.reviewed_by = admin_telegram_id
        payment.verified_at = datetime.now(timezone.utc)

    log.info(f"Admin {admin_telegram_id} rejected payment id={payment_id}: {reason}")
    return payment


# ── Queries ───────────────────────────────────────────────────────────────────

async def get_pending_manual_payments() -> list[Payment]:
    async with get_session() as session:
        result = await session.execute(
            select(Payment).where(
                and_(
                    Payment.gateway == PaymentGateway.upi_manual,
                    Payment.status == PaymentStatus.pending,
                )
            ).order_by(Payment.created_at.asc())
        )
        return list(result.scalars().all())


async def get_payments_by_status(status: PaymentStatus, limit: int = 20) -> list[Payment]:
    async with get_session() as session:
        result = await session.execute(
            select(Payment)
            .where(Payment.status == status)
            .order_by(Payment.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_user_payments(telegram_user_id: int) -> list[Payment]:
    async with get_session() as session:
        result = await session.execute(
            select(Payment)
            .where(Payment.telegram_user_id == telegram_user_id)
            .order_by(Payment.created_at.desc())
        )
        return list(result.scalars().all())


async def get_payment_by_id(payment_id: int) -> Optional[Payment]:
    async with get_session() as session:
        result = await session.execute(
            select(Payment).where(Payment.id == payment_id)
        )
        return result.scalar_one_or_none()


async def payment_stats() -> dict:
    from sqlalchemy import func
    async with get_session() as session:
        stats = {}
        for status in PaymentStatus:
            count = (await session.execute(
                select(func.count()).select_from(Payment).where(Payment.status == status)
            )).scalar_one()
            stats[status.value] = count
        total_revenue = (await session.execute(
            select(func.sum(Payment.amount)).where(Payment.status == PaymentStatus.successful)
        )).scalar_one() or 0
        stats["total_revenue"] = total_revenue
        return stats
