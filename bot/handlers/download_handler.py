"""
TerraFetch – Download handler: receives provider URLs from users.
"""
from __future__ import annotations

from aiogram import Router
from aiogram.types import Message

from services.subscription_service import has_active_subscription, get_active_plans
from services.upload_service import process_download
from utils.validators import is_valid_provider_url, normalise_url, detect_provider
from bot.keyboards.user_keyboards import welcome_keyboard

router = Router()


@router.message(lambda m: m.text and _looks_like_url(m.text))
async def handle_download_url(message: Message) -> None:
    url = normalise_url(message.text.strip())
    user_id = message.from_user.id

    # Check subscription
    if not await has_active_subscription(user_id):
        plans = await get_active_plans()
        await message.answer(
            "❌ <b>No active subscription.</b>\n\n"
            "Purchase a plan to download files.",
            parse_mode="HTML",
            reply_markup=welcome_keyboard(plans),
        )
        return

    # Validate provider URL
    if not is_valid_provider_url(url):
        provider = detect_provider(url)
        if provider:
            await message.answer(
                f"❌ <b>Invalid share link format.</b>\n\n"
                f"Please send a valid public share link.\n"
                f"Example TeraBox: <code>https://terabox.com/s/XXXXXXXX</code>",
                parse_mode="HTML",
            )
        else:
            await message.answer(
                "❌ <b>Unsupported link.</b>\n\n"
                "Only TeraBox and TeraShare public share links are supported.",
                parse_mode="HTML",
            )
        return

    # Launch download pipeline
    await process_download(message.bot, message, url, user_id)


def _looks_like_url(text: str) -> bool:
    t = text.strip().lower()
    return t.startswith("http://") or t.startswith("https://") or t.startswith("www.")
