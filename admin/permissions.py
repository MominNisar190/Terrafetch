"""
TerraFetch – Admin permission helpers.
"""
from __future__ import annotations

from aiogram.types import Message, CallbackQuery

from services.admin_service import is_admin, get_admin_role
from utils.logger import get_logger

log = get_logger(__name__)

ACCESS_DENIED_TEXT = "🚫 Access denied. You are not authorised to use this command."


async def require_admin(event: Message | CallbackQuery) -> bool:
    """
    Return True if the sender is an admin.
    Send an access-denied message and return False otherwise.
    Never rely on a hidden button as authorisation – always re-check the DB.
    """
    user = event.from_user
    if not user:
        return False

    if await is_admin(user.id):
        return True

    if isinstance(event, Message):
        await event.answer(ACCESS_DENIED_TEXT)
    elif isinstance(event, CallbackQuery):
        await event.answer(ACCESS_DENIED_TEXT, show_alert=True)

    log.warning(f"Unauthorised admin access attempt by {user.id} (@{user.username})")
    return False


async def require_owner(event: Message | CallbackQuery) -> bool:
    """Return True only for owners (highest privilege)."""
    user = event.from_user
    if not user:
        return False

    role = await get_admin_role(user.id)
    if role == "owner":
        return True

    if isinstance(event, Message):
        await event.answer("🚫 This action requires Owner privileges.")
    elif isinstance(event, CallbackQuery):
        await event.answer("🚫 Owner privilege required.", show_alert=True)
    return False
