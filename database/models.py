"""
TerraFetch – SQLAlchemy ORM models.
"""
from __future__ import annotations

import enum
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, relationship


class Base(DeclarativeBase):
    pass


# ── Enums ─────────────────────────────────────────────────────────────────────

class AdminRole(str, enum.Enum):
    owner = "owner"
    admin = "admin"


class SubscriptionStatus(str, enum.Enum):
    active = "active"
    expired = "expired"
    revoked = "revoked"


class SubscriptionSource(str, enum.Enum):
    payment = "payment"
    key = "key"
    manual = "manual"


class PaymentStatus(str, enum.Enum):
    pending = "pending"
    successful = "successful"
    failed = "failed"
    refunded = "refunded"
    rejected = "rejected"


class PaymentGateway(str, enum.Enum):
    razorpay = "razorpay"
    upi_manual = "upi_manual"


class DownloadStatus(str, enum.Enum):
    queued = "queued"
    downloading = "downloading"
    uploading = "uploading"
    completed = "completed"
    failed = "failed"
    cancelled = "cancelled"


# ── Tables ────────────────────────────────────────────────────────────────────

class Admin(Base):
    __tablename__ = "admins"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_id = Column(BigInteger, unique=True, nullable=False, index=True)
    username = Column(String(64), nullable=True)
    role = Column(Enum(AdminRole), nullable=False, default=AdminRole.admin)
    is_active = Column(Boolean, nullable=False, default=True)
    added_by = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_id = Column(BigInteger, unique=True, nullable=False, index=True)
    username = Column(String(64), nullable=True)
    first_name = Column(String(128), nullable=True)
    last_name = Column(String(128), nullable=True)
    is_banned = Column(Boolean, nullable=False, default=False)
    ban_reason = Column(String(256), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    last_active = Column(DateTime(timezone=True), onupdate=func.now(), server_default=func.now())

    subscriptions = relationship("Subscription", back_populates="user", lazy="select")
    payments = relationship("Payment", back_populates="user", lazy="select")
    downloads = relationship("Download", back_populates="user", lazy="select")
    key_redemptions = relationship("KeyRedemption", back_populates="user", lazy="select")


class Plan(Base):
    __tablename__ = "plans"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(128), nullable=False)
    price = Column(Integer, nullable=False)          # paise (100 = ₹1) or rupees – stored as rupees here
    duration_days = Column(Integer, nullable=False)
    is_active = Column(Boolean, nullable=False, default=True)
    description = Column(String(256), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), server_default=func.now())


class Subscription(Base):
    __tablename__ = "subscriptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_user_id = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=True)
    source = Column(Enum(SubscriptionSource), nullable=False)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(Enum(SubscriptionStatus), nullable=False, default=SubscriptionStatus.active)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="subscriptions")
    plan = relationship("Plan")

    __table_args__ = (
        Index("ix_subscriptions_user_status", "telegram_user_id", "status"),
    )


class VerificationKey(Base):
    __tablename__ = "verification_keys"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key_hash = Column(String(64), unique=True, nullable=False, index=True)
    key_prefix = Column(String(12), nullable=False)   # "TF-XXXX" for display
    access_duration_days = Column(Integer, nullable=False)   # days granted on redemption
    access_duration_hours = Column(Integer, nullable=False, default=0)  # extra hours
    max_uses = Column(Integer, nullable=False, default=1)
    current_uses = Column(Integer, nullable=False, default=0)
    redeem_by = Column(DateTime(timezone=True), nullable=True)   # last redemption date
    is_active = Column(Boolean, nullable=False, default=True)
    note = Column(String(256), nullable=True)
    created_by = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    redemptions = relationship("KeyRedemption", back_populates="key", lazy="select")


class KeyRedemption(Base):
    __tablename__ = "key_redemptions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    key_id = Column(Integer, ForeignKey("verification_keys.id", ondelete="CASCADE"), nullable=False, index=True)
    telegram_user_id = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False, index=True)
    activated_at = Column(DateTime(timezone=True), server_default=func.now())
    access_expires_at = Column(DateTime(timezone=True), nullable=False)

    key = relationship("VerificationKey", back_populates="redemptions")
    user = relationship("User", back_populates="key_redemptions")

    __table_args__ = (
        UniqueConstraint("key_id", "telegram_user_id", name="uq_key_user"),
    )


class Payment(Base):
    __tablename__ = "payments"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_user_id = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False, index=True)
    plan_id = Column(Integer, ForeignKey("plans.id"), nullable=True)
    amount = Column(Integer, nullable=False)          # rupees
    gateway = Column(Enum(PaymentGateway), nullable=False)
    gateway_order_id = Column(String(128), nullable=True, unique=True)
    gateway_payment_id = Column(String(128), nullable=True)
    utr_reference = Column(String(64), nullable=True)
    status = Column(Enum(PaymentStatus), nullable=False, default=PaymentStatus.pending)
    failure_reason = Column(String(256), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    verified_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by = Column(BigInteger, nullable=True)   # admin telegram_id for manual approvals

    user = relationship("User", back_populates="payments")
    plan = relationship("Plan")

    __table_args__ = (
        Index("ix_payments_status", "status"),
        Index("ix_payments_user", "telegram_user_id"),
    )


class Download(Base):
    __tablename__ = "downloads"

    id = Column(Integer, primary_key=True, autoincrement=True)
    telegram_user_id = Column(BigInteger, ForeignKey("users.telegram_id", ondelete="CASCADE"), nullable=False, index=True)
    provider = Column(String(32), nullable=False)
    original_url = Column(Text, nullable=False)
    file_name = Column(String(256), nullable=True)
    file_size = Column(BigInteger, nullable=True)
    status = Column(Enum(DownloadStatus), nullable=False, default=DownloadStatus.queued)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    user = relationship("User", back_populates="downloads")

    __table_args__ = (
        Index("ix_downloads_user_status", "telegram_user_id", "status"),
    )


class AdminLog(Base):
    __tablename__ = "admin_logs"

    id = Column(Integer, primary_key=True, autoincrement=True)
    admin_telegram_id = Column(BigInteger, nullable=False, index=True)
    action = Column(String(128), nullable=False)
    details = Column(Text, nullable=True)
    target_user_id = Column(BigInteger, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("ix_admin_logs_created", "created_at"),
    )


class Setting(Base):
    __tablename__ = "settings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    setting_key = Column(String(128), unique=True, nullable=False, index=True)
    setting_value = Column(Text, nullable=True)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now(), server_default=func.now())
