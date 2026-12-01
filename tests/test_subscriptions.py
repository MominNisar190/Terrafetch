"""
TerraFetch – Tests: subscription activation, extension, expiry, renewal modes.
"""
import pytest
from datetime import datetime, timedelta, timezone


@pytest.mark.asyncio
async def test_subscription_activation(tmp_path):
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/sub_test.db"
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
    from services.subscription_service import activate_subscription, has_active_subscription, get_active_subscription
    from database.models import SubscriptionSource

    async with get_session() as s:
        s.add(Plan(id=1, name="Daily", price=9, duration_days=1, is_active=True))

    await get_or_create_user(5001, "subtest", "SubTest")

    sub = await activate_subscription(5001, 1, SubscriptionSource.payment, 1)
    assert sub is not None
    assert await has_active_subscription(5001)

    # Expiry should be ~1 day from now
    now = datetime.now(timezone.utc)
    diff = sub.expires_at - now
    assert timedelta(hours=23) < diff < timedelta(hours=25)

    await engine.dispose()


@pytest.mark.asyncio
async def test_subscription_extension(tmp_path):
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/ext_test.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine
    engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal, get_session
    AsyncSessionLocal.configure(bind=engine)
    from database.models import Plan, SubscriptionSource
    from services.user_service import get_or_create_user
    from services.subscription_service import activate_subscription, extend_subscription, get_active_subscription

    async with get_session() as s:
        s.add(Plan(id=1, name="Monthly", price=90, duration_days=30, is_active=True))

    await get_or_create_user(6001, "extuser", "ExtUser")
    sub = await activate_subscription(6001, 1, SubscriptionSource.payment, 30)
    original_expiry = sub.expires_at

    extended = await extend_subscription(6001, 7, 999)
    # New expiry should be original + 7 days
    expected = original_expiry + timedelta(days=7)
    diff = abs((extended.expires_at - expected).total_seconds())
    assert diff < 5  # within 5 seconds

    await engine.dispose()


@pytest.mark.asyncio
async def test_subscription_expiry(tmp_path):
    """An expired subscription is not reported as active."""
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/exp_test.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine
    engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal, get_session
    AsyncSessionLocal.configure(bind=engine)
    from database.models import Plan, Subscription, SubscriptionSource, SubscriptionStatus
    from services.user_service import get_or_create_user
    from services.subscription_service import has_active_subscription
    from sqlalchemy import select

    async with get_session() as s:
        s.add(Plan(id=1, name="Expired Plan", price=9, duration_days=1, is_active=True))

    await get_or_create_user(7001, "expuser2", "ExpUser2")

    now = datetime.now(timezone.utc)
    async with get_session() as session:
        sub = Subscription(
            telegram_user_id=7001,
            plan_id=1,
            source=SubscriptionSource.payment,
            starts_at=now - timedelta(days=2),
            expires_at=now - timedelta(hours=1),
            status=SubscriptionStatus.active,
        )
        session.add(sub)

    assert not await has_active_subscription(7001)

    await engine.dispose()
