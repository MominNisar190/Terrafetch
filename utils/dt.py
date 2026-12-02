"""
TerraFetch – Datetime utilities.

SQLite (via aiosqlite) returns DateTime columns as naive datetime objects
even when defined as DateTime(timezone=True). This module provides a single
safe normalization function used everywhere naive/aware comparisons are made.
"""
from __future__ import annotations

from datetime import datetime, timezone


def ensure_utc(dt: datetime | None) -> datetime | None:
    """
    Return `dt` as a timezone-aware UTC datetime.
    If `dt` is already aware, return it unchanged.
    If `dt` is naive (from SQLite), attach UTC timezone (safe assumption
    because we always write UTC datetimes to the database).
    If `dt` is None, return None.
    """
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt
