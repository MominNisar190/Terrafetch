"""
TerraFetch – Download handler: receives provider URLs from users.
Handles plain text URLs, forwarded links, and Telegram link previews.
"""
from __future__ import annotations

import re

from aiogram import Router
from aiogram.types import Message
from aiogram.enums import MessageEntityType

from services.subscription_service import has_active_subscription, get_active_plans
from services.upload_service import process_download
from utils.validators import is_valid_provider_url, normalise_url, detect_provider
from bot.keyboards.user_keyboards import welcome_keyboard

router = Router()

# All supported provider domains in one pattern for fast detection
_PROVIDER_URL_RE = re.compile(
    r"https?://(?:www\.)?(?:"
    r"terabox\.com|1024tera\.com|teraboxapp\.com|nephobox\.com|"
    r"4funbox\.co|mirrobox\.com|momerybox\.com|tibibox\.com|dubox\.com|"
    r"terashare\.co|terashare\.me|terasharefile\.com|"
    r"terashare\.app|terashare\.net|terashare\.org|terashare\.io"
    r")[^\s]*",
    re.IGNORECASE,
)


def _extract_provider_url(message: Message) -> str | None:
    """
    Extract a provider URL from a message.
    Checks in order:
    1. Message entities (clickable links Telegram already parsed)
    2. Plain text regex scan
    3. Full message text if it looks like a URL
    """
    # 1. Check entities first — most reliable
    if message.entities:
        for entity in message.entities:
            if entity.type in (MessageEntityType.URL, MessageEntityType.TEXT_LINK):
                # TEXT_LINK has the URL in entity.url
                url = entity.url if entity.type == MessageEntityType.TEXT_LINK else None
                if not url and message.text:
                    url = message.text[entity.offset: entity.offset + entity.length]
                if url:
                    m = _PROVIDER_URL_RE.match(url)
                    if m:
                        return url

    # 2. Regex scan entire message text
    if message.text:
        m = _PROVIDER_URL_RE.search(message.text)
        if m:
            return m.group(0)

    # 3. Caption (forwarded media with link in caption)
    if message.caption:
        m = _PROVIDER_URL_RE.search(message.caption)
        if m:
            return m.group(0)

    return None


def _message_has_any_url(message: Message) -> bool:
    """Quick check: does this message contain anything URL-like?"""
    text = message.text or message.caption or ""
    return bool(
        "http" in text.lower() or
        "www." in text.lower() or
        (message.entities and any(
            e.type in (MessageEntityType.URL, MessageEntityType.TEXT_LINK)
            for e in message.entities
        ))
    )


@router.message(lambda m: _message_has_any_url(m))
async def handle_download_url(message: Message) -> None:
    user_id = message.from_user.id

    # Extract provider URL from message
    raw_url = _extract_provider_url(message)

    if not raw_url:
        # Has a URL but it's not from a supported provider — ignore silently
        # (don't respond to every random link user sends)
        return

    url = normalise_url(raw_url)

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

    # Validate URL format
    if not is_valid_provider_url(url):
        await message.answer(
            "❌ <b>Invalid share link format.</b>\n\n"
            "Send a direct public share link.\n\n"
            "TeraBox format: <code>https://terabox.com/s/XXXXXXXX</code>\n"
            "TeraShare format: <code>https://terasharefile.com/s/XXXXXXXX</code>",
            parse_mode="HTML",
        )
        return

    # Launch download pipeline
    await process_download(message.bot, message, url, user_id)
