"""
TerraFetch – Tests: verification key generation, redemption, expiry, limits.
"""
import asyncio
import pytest
from datetime import datetime, timedelta, timezone

from utils.security import generate_verification_key, generate_keys_batch, hash_key
from utils.validators import is_valid_verification_key


# ── Key format tests ──────────────────────────────────────────────────────────

def test_key_format():
    key = generate_verification_key()
    assert key.startswith("TF-")
    parts = key.split("-")
    assert len(parts) == 4
    for part in parts[1:]:
        assert len(part) == 4

def test_key_format_valid():
    key = generate_verification_key()
    assert is_valid_verification_key(key)

def test_invalid_key_format():
    assert not is_valid_verification_key("INVALID-KEY")
    assert not is_valid_verification_key("TF-123-456-789")     # wrong char count
    assert not is_valid_verification_key("tf-ABCD-EFGH-IJKL")  # lowercase

def test_bulk_key_uniqueness():
    keys = generate_keys_batch(100)
    assert len(keys) == 100
    assert len(set(keys)) == 100  # All unique

def test_key_hash_deterministic():
    key = "TF-ABCD-EFGH-IJKL"
    h1 = hash_key(key)
    h2 = hash_key(key)
    assert h1 == h2
    assert len(h1) == 64  # SHA-256 hex

def test_key_hash_different_keys():
    k1 = generate_verification_key()
    k2 = generate_verification_key()
    assert hash_key(k1) != hash_key(k2)


# ── Database-dependent tests (use pytest-asyncio) ─────────────────────────────

@pytest.mark.asyncio
async def test_key_generation_and_redemption(tmp_path, monkeypatch):
    """Full key generation → redemption → subscription activation flow."""
    import os
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path}/test.db")
    monkeypatch.setenv("BOT_TOKEN", "1234567890:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
    monkeypatch.setenv("OWNER_TELEGRAM_IDS", "999")

    # Re-import config with patched env
    import importlib
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/test.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database.database import init_db, engine
    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker

    # Use fresh engine for test DB
    test_engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with test_engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal
    AsyncSessionLocal.configure(bind=test_engine)

    # Seed a plan
    from database.database import get_session
    from database.models import Plan
    async with get_session() as session:
        session.add(Plan(name="Test Plan", price=9, duration_days=1, is_active=True))

    # Generate key
    from services.key_service import generate_keys, redeem_key
    keys = await generate_keys(
        count=1,
        access_duration_days=7,
        max_uses=1,
        redeem_by_days=30,
        created_by=999,
    )
    assert len(keys) == 1
    key = keys[0]
    assert is_valid_verification_key(key)

    # Register user
    from services.user_service import get_or_create_user
    await get_or_create_user(12345, "testuser", "Test")

    # Redeem
    ok, msg = await redeem_key(key, 12345)
    assert ok, f"Redemption failed: {msg}"
    assert "✅" in msg

    # Cannot redeem same key twice by same user
    ok2, msg2 = await redeem_key(key, 12345)
    assert not ok2
    assert "already redeemed" in msg2

    # Subscription should be active
    from services.subscription_service import has_active_subscription
    assert await has_active_subscription(12345)

    await test_engine.dispose()


@pytest.mark.asyncio
async def test_key_max_uses(tmp_path, monkeypatch):
    """Key with max_uses=1 cannot be redeemed by a second user."""
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/test2.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine
    test_engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with test_engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal
    AsyncSessionLocal.configure(bind=test_engine)

    from services.user_service import get_or_create_user
    from services.key_service import generate_keys, redeem_key

    await get_or_create_user(1001, "user1", "User1")
    await get_or_create_user(1002, "user2", "User2")

    keys = await generate_keys(count=1, access_duration_days=1, max_uses=1, created_by=999)
    key = keys[0]

    ok1, _ = await redeem_key(key, 1001)
    assert ok1

    ok2, msg2 = await redeem_key(key, 1002)
    assert not ok2
    assert "maximum usage" in msg2

    await test_engine.dispose()


@pytest.mark.asyncio
async def test_expired_redeem_window(tmp_path, monkeypatch):
    """Key past its redeem_by date cannot be redeemed."""
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/test3.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine
    test_engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with test_engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal, get_session
    AsyncSessionLocal.configure(bind=test_engine)

    from services.user_service import get_or_create_user
    from services.key_service import generate_keys, redeem_key
    from database.models import VerificationKey
    from utils.security import hash_key
    from sqlalchemy import select

    await get_or_create_user(2001, "expuser", "ExpUser")

    # Generate key with 30-day window
    keys = await generate_keys(count=1, access_duration_days=7, redeem_by_days=30, created_by=999)
    key = keys[0]

    # Manually set redeem_by to the past
    h = hash_key(key)
    async with get_session() as session:
        result = await session.execute(select(VerificationKey).where(VerificationKey.key_hash == h))
        vk = result.scalar_one()
        vk.redeem_by = datetime.now(timezone.utc) - timedelta(days=1)

    ok, msg = await redeem_key(key, 2001)
    assert not ok
    assert "expired" in msg.lower()

    await test_engine.dispose()
