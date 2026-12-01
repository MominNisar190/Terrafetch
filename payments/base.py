"""
TerraFetch – Payment gateway base interface.
"""
from __future__ import annotations
from abc import ABC, abstractmethod


class PaymentGatewayBase(ABC):
    name: str = "base"

    @abstractmethod
    async def create_order(self, amount: int, user_id: int, plan_id: int) -> dict:
        """Create a payment order. Returns dict with at least 'order_id'."""

    @abstractmethod
    async def verify_payment(self, **kwargs) -> bool:
        """Verify a payment. Returns True if verified."""
