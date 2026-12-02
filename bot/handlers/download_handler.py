"""
TerraFetch – Download handler.
Flow: Platform select → Send link → Verify link → Choose quality → Download
"""
from __future__ import annotations

import hashlib
import re

from aiogram import Router
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, CallbackQuery
from aiogram.enums import MessageEntityType

from services.subscription_service import has_active_subscription, get_active_plans
from services.upload_service import process_download
from bot.keyboards.user_keyboards import (
    quality_keyboard, back_to_platforms_keyboard,
    back_to_start_keyboard, cancel_keyboard,
    active_subscription_keyboard, platform_keyboard,
    welcome_keyboard,
)
from utils.logger import get_logger

log = get_logger(__name__)
router = Router()

# ── FSM ───────────────────────────────────────────────────────────────────────

class DownloadStates(StatesGroup):
    waiting_link = State()
    waiting_quality = State()


# Platform config
PLATFORM_INFO = {
    "terabox": {
        "name": "TeraBox",
        "emoji": "📦",
        "hint": (
            "Example: <code>https://terabox.com/s/XXXXXXXX</code>\n"
            "or <code>https://terasharefile.com/s/XXXXXXXX</code>"
        ),
        # terasharefile.com is a TeraBox redirect — keep it here
        "domains": [
            "terabox.com", "1024tera.com", "teraboxapp.com", "nephobox.com",
            "4funbox.co", "mirrobox.com", "momerybox.com", "tibibox.com",
            "dubox.com", "box.dubox.com", "terasharefile.com",
            "terabox.app", "1024terabox.com",
        ],
    },
    "terashare": {
        "name": "TeraShare",
        "emoji": "🗂",
        # terashare.co / terashare.me ONLY — terasharefile.com is NOT TeraShare
        "hint": (
            "Example: <code>https://terashare.co/f/XXXXXXXX</code>\n"
            "or <code>https://terashare.me/s/XXXXXXXX</code>"
        ),
        "domains": [
            "terashare.co", "terashare.me", "terashare.app",
            "terashare.net", "terashare.org", "terashare.io",
        ],
    },
    "instagram": {
        "name": "Instagram",
        "emoji": "📸",
        "hint": "Example: <code>https://www.instagram.com/reel/XXXXXXXX/</code>",
        "domains": ["instagram.com", "www.instagram.com", "instagr.am"],
    },
    "youtube": {
        "name": "YouTube",
        "emoji": "▶️",
        "hint": (
            "Example: <code>https://youtube.com/watch?v=XXXXXXXX</code>\n"
            "or short: <code>https://youtu.be/XXXXXXXX</code>"
        ),
        "domains": [
            "youtube.com", "www.youtube.com", "youtu.be",
            "m.youtube.com", "music.youtube.com",
        ],
    },
}

# URL hash → actual URL cache (in-memory, cleared on restart)
_url_cache: dict[str, str] = {}


def _url_hash(url: str) -> str:
    return hashlib.md5(url.encode()).hexdigest()[:12]


def _extract_url_from_message(message: Message) -> str | None:
    """Extract first URL from message text or entities."""
    if message.entities:
        for entity in message.entities:
            if entity.type == MessageEntityType.URL and message.text:
                url = message.text[entity.offset: entity.offset + entity.length]
                if url.startswith("http"):
                    return url
            elif entity.type == MessageEntityType.TEXT_LINK and entity.url:
                return entity.url
    if message.text:
        m = re.search(r"https?://[^\s]+", message.text)
        if m:
            return m.group(0)
    return None


def _validate_url_for_platform(url: str, platform: str) -> bool:
    """Check if the URL belongs to the selected platform."""
    try:
        from urllib.parse import urlparse
        hostname = (urlparse(url).hostname or "").lower().lstrip("www.")
    except Exception:
        return False
    domains = PLATFORM_INFO.get(platform, {}).get("domains", [])
    for d in domains:
        clean_d = d.lstrip("www.")
        if hostname == clean_d or hostname.endswith("." + clean_d):
            return True
    return False


# ── Platform selection callbacks ──────────────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("platform:"))
async def cb_platform_selected(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    platform = callback.data.split(":")[1]
    user_id = callback.from_user.id

    if not await has_active_subscription(user_id):
        plans = await get_active_plans()
        await callback.message.edit_text(
            "❌ <b>No active subscription.</b>\n\nPurchase a plan to download files.",
            parse_mode="HTML",
            reply_markup=welcome_keyboard(plans),
        )
        return

    info = PLATFORM_INFO.get(platform)
    if not info:
        await callback.answer("Unknown platform.", show_alert=True)
        return

    await state.set_state(DownloadStates.waiting_link)
    await state.update_data(platform=platform)

    await callback.message.edit_text(
        f"{info['emoji']} <b>{info['name']} Downloader</b>\n\n"
        f"Send your <b>{info['name']}</b> link below.\n\n"
        f"{info['hint']}",
        parse_mode="HTML",
        reply_markup=back_to_platforms_keyboard(),
    )


@router.callback_query(lambda c: c.data == "back_to_platforms")
async def cb_back_to_platforms(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    await state.clear()
    await callback.message.edit_text(
        "🌐 <b>Select a platform to download from:</b>",
        parse_mode="HTML",
        reply_markup=platform_keyboard(),
    )


# ── Link received ─────────────────────────────────────────────────────────────

@router.message(DownloadStates.waiting_link)
async def receive_link(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    platform = data.get("platform", "")
    info = PLATFORM_INFO.get(platform, {})

    url = _extract_url_from_message(message)

    if not url:
        await message.answer(
            f"❌ No link found in your message.\n\nPlease send a valid {info.get('name','')} link.\n{info.get('hint','')}",
            parse_mode="HTML",
            reply_markup=cancel_keyboard(),
        )
        return

    # Validate link belongs to selected platform
    if not _validate_url_for_platform(url, platform):
        await message.answer(
            f"❌ <b>Wrong link!</b>\n\n"
            f"You selected <b>{info.get('name','')}</b> but sent a different platform link.\n\n"
            f"Please send a valid {info.get('name','')} link.\n{info.get('hint','')}",
            parse_mode="HTML",
            reply_markup=back_to_platforms_keyboard(),
        )
        return

    # Store URL in cache
    h = _url_hash(url)
    _url_cache[h] = url

    await state.set_state(DownloadStates.waiting_quality)
    await state.update_data(url=url, url_hash=h)

    # Show quality selection
    await message.answer(
        f"✅ <b>Link verified!</b>\n\n"
        f"Platform: <b>{info.get('emoji','')} {info.get('name','')}</b>\n"
        f"Link: <code>{url[:60]}{'...' if len(url)>60 else ''}</code>\n\n"
        f"<b>Select download quality:</b>",
        parse_mode="HTML",
        reply_markup=quality_keyboard(platform, url),
    )


# ── Quality selection ─────────────────────────────────────────────────────────

@router.callback_query(lambda c: c.data and c.data.startswith("quality:"))
async def cb_quality_selected(callback: CallbackQuery, state: FSMContext) -> None:
    await callback.answer()
    parts = callback.data.split(":")
    # quality:platform:level:url_hash
    if len(parts) != 4:
        await callback.answer("Invalid selection.", show_alert=True)
        return

    _, platform, quality_level, url_hash = parts
    user_id = callback.from_user.id

    # Check subscription again
    if not await has_active_subscription(user_id):
        await state.clear()
        plans = await get_active_plans()
        await callback.message.edit_text(
            "❌ <b>Subscription expired.</b>",
            parse_mode="HTML",
            reply_markup=welcome_keyboard(plans),
        )
        return

    # Retrieve URL from cache or state
    url = _url_cache.get(url_hash)
    if not url:
        fsm_data = await state.get_data()
        url = fsm_data.get("url")

    if not url:
        await callback.message.edit_text(
            "❌ Link expired. Please send the link again.",
            reply_markup=back_to_platforms_keyboard(),
        )
        await state.clear()
        return

    quality_labels = {"low": "🔵 Low", "mid": "🟡 Medium", "high": "🟢 High (Original)"}
    quality_label = quality_labels.get(quality_level, quality_level)

    await state.clear()
    await callback.message.edit_text(
        f"⏳ <b>Processing…</b>\n\n"
        f"Platform: <b>{PLATFORM_INFO.get(platform, {}).get('emoji', '')} "
        f"{PLATFORM_INFO.get(platform, {}).get('name', platform)}</b>\n"
        f"Quality: <b>{quality_label}</b>\n\n"
        f"Please wait…",
        parse_mode="HTML",
    )

    # Launch download pipeline
    await process_download(
        bot=callback.bot,
        message=callback.message,
        url=url,
        telegram_user_id=user_id,
        platform=platform,
        quality=quality_level,
    )
