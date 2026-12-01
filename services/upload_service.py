"""
TerraFetch – Upload service.
Downloads a file via a provider adapter and uploads it to Telegram.
Provides live progress editing.
"""
from __future__ import annotations

import asyncio
import os
import time
import uuid
from pathlib import Path

from aiogram import Bot
from aiogram.types import Message, FSInputFile

import config
from providers import get_provider
from providers.base import ProviderError, FileMetadata
from services.cleanup_service import delete_file_safe, has_enough_space
from services.download_service import (
    create_download_record,
    update_download,
    get_user_semaphore,
    get_global_semaphore,
)
from database.models import DownloadStatus
from utils.logger import get_logger
from utils.validators import detect_provider, normalise_url

log = get_logger(__name__)

# Progress update interval (seconds) – avoid Telegram rate limits
PROGRESS_UPDATE_INTERVAL = 3.0


def _format_size(b: int) -> str:
    if b == 0:
        return "unknown"
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TB"


def _format_speed(bps: float) -> str:
    return _format_size(int(bps)) + "/s"


async def process_download(
    bot: Bot,
    message: Message,
    url: str,
    telegram_user_id: int,
) -> None:
    """
    Full pipeline: validate → fetch metadata → download → upload → cleanup.
    Sends progress updates by editing a status message.
    """
    url = normalise_url(url)
    provider_name = detect_provider(url)

    if not provider_name:
        await message.answer(
            "❌ Unrecognised link. Please send a valid TeraBox or TeraShare public share link."
        )
        return

    provider = get_provider(url)
    if not provider:
        await message.answer("❌ No provider available for this link.")
        return

    # Create DB record
    dl_record = await create_download_record(telegram_user_id, provider_name, url)

    # Status message (will be edited for progress)
    status_msg = await message.answer(
        f"⏳ <b>Processing your link…</b>\nProvider: <code>{provider_name}</code>",
        parse_mode="HTML",
    )

    async def edit(text: str) -> None:
        try:
            await status_msg.edit_text(text, parse_mode="HTML")
        except Exception:
            pass

    dest_path: Path | None = None

    try:
        # Acquire semaphores
        user_sem = get_user_semaphore(telegram_user_id)
        global_sem = get_global_semaphore()
        if user_sem.locked():
            await edit("⏳ You already have a download in progress. Please wait for it to finish.")
            await update_download(dl_record.id, status=DownloadStatus.cancelled)
            return

        async with global_sem:
            async with user_sem:
                await edit("🔍 <b>Resolving file info…</b>")
                await update_download(dl_record.id, status=DownloadStatus.downloading)

                # Get metadata
                try:
                    metadata: FileMetadata = await provider.get_metadata(url)
                except ProviderError as e:
                    await edit(f"❌ <b>Could not resolve link:</b>\n{e}")
                    await update_download(dl_record.id, status=DownloadStatus.failed, error_message=str(e))
                    return

                # Size checks
                if metadata.file_size > config.MAX_DOWNLOAD_SIZE:
                    msg = (
                        f"❌ <b>File too large.</b>\n"
                        f"Size: <code>{_format_size(metadata.file_size)}</code>\n"
                        f"Limit: <code>{_format_size(config.MAX_DOWNLOAD_SIZE)}</code>"
                    )
                    await edit(msg)
                    await update_download(dl_record.id, status=DownloadStatus.failed, error_message="File too large")
                    return

                if metadata.file_size > config.TELEGRAM_MAX_UPLOAD_BYTES:
                    msg = (
                        f"❌ <b>File exceeds Telegram's 50 MB upload limit.</b>\n"
                        f"File size: <code>{_format_size(metadata.file_size)}</code>\n\n"
                        f"Telegram bots can only send files up to 50 MB without a local Bot API server."
                    )
                    await edit(msg)
                    await update_download(dl_record.id, status=DownloadStatus.failed, error_message="Exceeds Telegram limit")
                    return

                if not has_enough_space(metadata.file_size or 100 * 1024 * 1024):
                    await edit("❌ <b>Insufficient disk space.</b> Please try again later.")
                    await update_download(dl_record.id, status=DownloadStatus.failed, error_message="No disk space")
                    return

                await update_download(
                    dl_record.id,
                    file_name=metadata.file_name,
                    file_size=metadata.file_size,
                )

                # Prepare temp file
                unique_name = f"{uuid.uuid4().hex}_{metadata.file_name}"
                dest_path = config.TEMP_DOWNLOAD_DIR / unique_name

                await edit(
                    f"⬇️ <b>Downloading…</b>\n"
                    f"📄 <code>{metadata.file_name}</code>\n"
                    f"📦 Size: <code>{_format_size(metadata.file_size)}</code>\n"
                    f"Progress: <code>0%</code>"
                )

                # Stream download with progress
                start_time = time.monotonic()
                last_update = 0.0
                last_bytes = 0

                async for downloaded, total in provider.stream_download(metadata, str(dest_path)):
                    now = time.monotonic()
                    if now - last_update >= PROGRESS_UPDATE_INTERVAL:
                        elapsed = now - start_time
                        bps = downloaded / elapsed if elapsed > 0 else 0
                        pct = int(downloaded / total * 100) if total > 0 else 0
                        bar = "▓" * (pct // 10) + "░" * (10 - pct // 10)
                        await edit(
                            f"⬇️ <b>Downloading…</b>\n"
                            f"📄 <code>{metadata.file_name}</code>\n"
                            f"[{bar}] <code>{pct}%</code>\n"
                            f"📥 <code>{_format_size(downloaded)}</code> / <code>{_format_size(total)}</code>\n"
                            f"⚡ <code>{_format_speed(bps)}</code>"
                        )
                        last_update = now

                # Verify file exists and has content
                if not dest_path.exists() or dest_path.stat().st_size == 0:
                    raise ProviderError("Downloaded file is empty or missing.")

                actual_size = dest_path.stat().st_size
                await update_download(dl_record.id, status=DownloadStatus.uploading, file_size=actual_size)
                await edit(
                    f"📤 <b>Uploading to Telegram…</b>\n"
                    f"📄 <code>{metadata.file_name}</code>\n"
                    f"📦 <code>{_format_size(actual_size)}</code>"
                )

                # Upload
                await _upload_file(bot, message, metadata, dest_path)

                await update_download(dl_record.id, status=DownloadStatus.completed, completed=True)
                await edit(
                    f"✅ <b>Done!</b>\n"
                    f"📄 <code>{metadata.file_name}</code>\n"
                    f"📦 <code>{_format_size(actual_size)}</code>"
                )

    except ProviderError as e:
        log.error(f"ProviderError for user {telegram_user_id}: {e}")
        await edit(f"❌ <b>Download failed:</b>\n{e}")
        await update_download(dl_record.id, status=DownloadStatus.failed, error_message=str(e))

    except asyncio.TimeoutError:
        await edit("❌ <b>Download timed out.</b> Please try again.")
        await update_download(dl_record.id, status=DownloadStatus.failed, error_message="Timeout")

    except Exception as e:
        log.exception(f"Unexpected error in download pipeline for user {telegram_user_id}")
        await edit(f"❌ <b>An unexpected error occurred.</b>\nPlease try again or contact support.")
        await update_download(dl_record.id, status=DownloadStatus.failed, error_message=str(e))

    finally:
        if dest_path:
            delete_file_safe(dest_path)


async def _upload_file(
    bot: Bot,
    message: Message,
    metadata: FileMetadata,
    dest_path: Path,
) -> None:
    """Choose the correct Telegram send method based on MIME type."""
    mime = metadata.mime_type
    file_input = FSInputFile(str(dest_path), filename=metadata.file_name)
    caption = f"📄 <b>{metadata.file_name}</b>\n📦 {_format_size(dest_path.stat().st_size)}"

    if mime.startswith("video/"):
        await message.answer_video(file_input, caption=caption, parse_mode="HTML")
    elif mime.startswith("audio/"):
        await message.answer_audio(file_input, caption=caption, parse_mode="HTML")
    elif mime.startswith("image/") and not mime == "image/gif":
        await message.answer_photo(file_input, caption=caption, parse_mode="HTML")
    else:
        await message.answer_document(file_input, caption=caption, parse_mode="HTML")
