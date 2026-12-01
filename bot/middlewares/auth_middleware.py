"""
TerraFetch – Auth middleware.
1. Registers/updates users on every update.
2. Blocks banned users.
3. Blocks all non-admin users when maintenance mode is on.
"""
from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject, Message, CallbackQuery

from services.user_service import get_or_create_user, is_user_banned
from database.database import get_setting
from utils.logger import get_logger

log = get_logger(__name__)


class AuthMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = None

        if isinstance(event, Message) and event.from_user:
            user = event.from_user
        elif isinstance(event, CallbackQuery) and event.from_user:
            user = event.from_user

        if user:
            # Register or update user in DB
            await get_or_create_user(
                telegram_id=user.id,
                username=user.username,
                first_name=user.first_name,
                last_name=user.last_name,
            )

            # Block banned users
            if await is_user_banned(user.id):
                if isinstance(event, Message):
                    await event.answer("🚫 Your account has been banned. Contact support.")
                elif isinstance(event, CallbackQuery):
                    await event.answer("🚫 Your account has been banned.", show_alert=True)
                return

            # Maintenance mode: only admins pass through
            maintenance = await get_setting("maintenance_mode", "false")
            if maintenance == "true":
                from services.admin_service import is_admin
                if not await is_admin(user.id):
                    if isinstance(event, Message):
                        await event.answer(
                            "🔧 <b>TerraFetch is under maintenance.</b>\n\n"
                            "Please try again later.",
                            parse_mode="HTML",
                        )
                    elif isinstance(event, CallbackQuery):
                        await event.answer(
                            "🔧 Bot is under maintenance. Try again later.",
                            show_alert=True,
                        )
                    return

        return await handler(event, data)
