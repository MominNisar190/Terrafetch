"""
TerraFetch – Manual UPI payment helpers (placeholder module).
Core logic is in services/payment_service.py.
"""
from __future__ import annotations

import config


def get_upi_payment_instructions(amount: int) -> str:
    if not config.UPI_ENABLED:
        return "UPI payments are not configured."
    return (
        f"Send ₹{amount} to UPI ID: {config.UPI_ID}\n"
        f"Then submit your UTR/transaction reference to the bot."
    )
