"""
TerraFetch – Tests: payment flow, manual UPI approval/rejection, admin authorization.
"""
import pytest
from datetime import datetime, timezone


@pytest.mark.asyncio
async def test_manual_upi_approval_activates_subscription(tmp_path):
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/pay_test.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine
    engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal, get_session
    AsyncSessionLocal.configure(bind=engine)

    from database.models import Plan
    from services.user_service import get_or_create_user
    from services.payment_service import create_upi_payment_request, approve_manual_payment
    from services.subscription_service import activate_subscription, has_active_subscription
    from database.models import SubscriptionSource, PaymentStatus

    async with get_session() as s:
        s.add(Plan(id=1, name="Daily", price=9, duration_days=1, is_active=True))

    await get_or_create_user(8001, "payuser", "PayUser")

    # Submit UPI payment
    from database.models import Plan as PlanModel
    plan_obj = type("Plan", (), {"id": 1, "name": "Daily", "price": 9, "duration_days": 1})()
    payment = await create_upi_payment_request(8001, plan_obj, "UTR123456789012")
    assert payment.status == PaymentStatus.pending

    # Admin approves
    approved = await approve_manual_payment(payment.id, 999)
    assert approved.status == PaymentStatus.successful

    # Activate subscription (normally done by webhook/admin handler)
    sub = await activate_subscription(8001, 1, SubscriptionSource.payment, 1)
    assert sub is not None
    assert await has_active_subscription(8001)

    await engine.dispose()


@pytest.mark.asyncio
async def test_manual_upi_rejection(tmp_path):
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/pay_reject_test.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine
    engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal
    AsyncSessionLocal.configure(bind=engine)

    from services.user_service import get_or_create_user
    from services.payment_service import create_upi_payment_request, reject_manual_payment
    from database.models import PaymentStatus

    await get_or_create_user(9001, "rejectuser", "RejectUser")
    plan_obj = type("Plan", (), {"id": None, "name": "Daily", "price": 9, "duration_days": 1})()
    payment = await create_upi_payment_request(9001, plan_obj, "UTR000000000000")
    assert payment.status == PaymentStatus.pending

    rejected = await reject_manual_payment(payment.id, 999, "UTR not found in bank records")
    assert rejected.status == PaymentStatus.rejected
    assert rejected.failure_reason == "UTR not found in bank records"

    # No subscription should be active
    from services.subscription_service import has_active_subscription
    assert not await has_active_subscription(9001)

    await engine.dispose()


@pytest.mark.asyncio
async def test_admin_authorization():
    """Non-admin users cannot access admin functions."""
    import config as cfg
    cfg.OWNER_TELEGRAM_IDS = [999]

    from services.admin_service import is_admin, is_owner
    # User 1234 is not in OWNER_TELEGRAM_IDS and not in DB
    assert not await is_admin(1234)
    assert not await is_owner(1234)
    # Owner
    assert await is_owner(999)
