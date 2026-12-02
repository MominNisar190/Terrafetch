"""
TerraFetch – Upload service.
Downloads a file via provider adapters and uploads it to Telegram.
Supports: TeraBox, TeraShare, YouTube, Instagram
Quality levels: low / mid / high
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
from utils.validators import normalise_url

log = get_logger(__name__)

PROGRESS_UPDATE_INTERVAL = 3.0


def _format_size(b: int) -> str:
    if b <= 0:
        return "unknown"
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024:
            return f"{b:.1f} {unit}"
        b /= 1024
    return f"{b:.1f} TB"


def _format_speed(bps: float) -> str:
    return _format_size(int(bps)) + "/s"


# ── Main pipeline ─────────────────────────────────────────────────────────────

async def process_download(
    bot: Bot,
    message: Message,
    url: str,
    telegram_user_id: int,
    platform: str = "terabox",
    quality: str = "high",
) -> None:
    url = normalise_url(url)
    dl_record = await create_download_record(telegram_user_id, platform, url)

    async def edit(text: str) -> None:
        try:
            await message.edit_text(text, parse_mode="HTML")
        except Exception:
            pass

    dest_path: Path | None = None

    try:
        user_sem  = get_user_semaphore(telegram_user_id)
        global_sem = get_global_semaphore()

        if user_sem.locked():
            await edit("⏳ You already have a download in progress. Please wait.")
            await update_download(dl_record.id, status=DownloadStatus.cancelled)
            return

        async with global_sem:
            async with user_sem:
                await update_download(dl_record.id, status=DownloadStatus.downloading)

                # Route to correct handler
                if platform in ("youtube", "instagram"):
                    dest_path = await _ytdlp_download(
                        message, dl_record.id, url, platform, quality, edit
                    )
                else:
                    dest_path = await _provider_download(
                        message, dl_record.id, url, platform, quality, edit
                    )

                if dest_path is None:
                    return  # Error already reported inside helpers

                actual_size = dest_path.stat().st_size
                await update_download(dl_record.id, status=DownloadStatus.uploading, file_size=actual_size)
                await edit(
                    f"📤 <b>Uploading to Telegram…</b>\n"
                    f"📦 <code>{_format_size(actual_size)}</code>"
                )

                await _upload_file(bot, message, dest_path, platform)

                await update_download(dl_record.id, status=DownloadStatus.completed, completed=True)
                await edit(
                    f"✅ <b>Done!</b>\n"
                    f"📦 <code>{_format_size(actual_size)}</code>"
                )

    except ProviderError as e:
        log.error(f"ProviderError for {telegram_user_id}: {e}")
        await edit(f"❌ <b>Download failed:</b>\n{e}")
        await update_download(dl_record.id, status=DownloadStatus.failed, error_message=str(e))
    except asyncio.TimeoutError:
        await edit("❌ <b>Download timed out.</b> Please try again.")
        await update_download(dl_record.id, status=DownloadStatus.failed, error_message="Timeout")
    except Exception as e:
        log.exception(f"Unexpected error for {telegram_user_id}: {e}")
        await edit("❌ <b>An unexpected error occurred.</b>\nPlease try again or contact support.")
        await update_download(dl_record.id, status=DownloadStatus.failed, error_message=str(e))
    finally:
        if dest_path:
            delete_file_safe(dest_path)


# ── TeraBox / TeraShare provider pipeline ────────────────────────────────────

async def _provider_download(
    message: Message,
    dl_id: int,
    url: str,
    platform: str,
    quality: str,
    edit,
) -> Path | None:
    from providers import get_provider
    provider = get_provider(url)
    if not provider:
        await edit("❌ <b>No provider available for this link.</b>")
        await update_download(dl_id, status=DownloadStatus.failed, error_message="No provider")
        return None

    await edit("🔍 <b>Resolving file info…</b>")

    try:
        metadata: FileMetadata = await provider.get_metadata(url)
    except ProviderError as e:
        await edit(f"❌ <b>Could not resolve link:</b>\n{e}")
        await update_download(dl_id, status=DownloadStatus.failed, error_message=str(e))
        return None

    # Size checks
    if metadata.file_size > config.MAX_DOWNLOAD_SIZE:
        await edit(
            f"❌ <b>File too large.</b>\n"
            f"Size: <code>{_format_size(metadata.file_size)}</code>\n"
            f"Limit: <code>{_format_size(config.MAX_DOWNLOAD_SIZE)}</code>"
        )
        await update_download(dl_id, status=DownloadStatus.failed, error_message="File too large")
        return None

    if metadata.file_size > config.TELEGRAM_MAX_UPLOAD_BYTES:
        await edit(
            f"❌ <b>File exceeds Telegram's 50 MB upload limit.</b>\n"
            f"File: <code>{metadata.file_name}</code>\n"
            f"Size: <code>{_format_size(metadata.file_size)}</code>"
        )
        await update_download(dl_id, status=DownloadStatus.failed, error_message="Exceeds Telegram limit")
        return None

    if not has_enough_space(metadata.file_size or 100 * 1024 * 1024):
        await edit("❌ <b>Insufficient disk space.</b>")
        await update_download(dl_id, status=DownloadStatus.failed, error_message="No disk space")
        return None

    await update_download(dl_id, file_name=metadata.file_name, file_size=metadata.file_size)

    unique_name = f"{uuid.uuid4().hex}_{metadata.file_name}"
    dest_path = config.TEMP_DOWNLOAD_DIR / unique_name

    await edit(
        f"⬇️ <b>Downloading…</b>\n"
        f"📄 <code>{metadata.file_name}</code>\n"
        f"📦 <code>{_format_size(metadata.file_size)}</code>\n"
        f"[░░░░░░░░░░] 0%"
    )

    start_time = time.monotonic()
    last_update = 0.0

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

    if not dest_path.exists() or dest_path.stat().st_size == 0:
        raise ProviderError("Downloaded file is empty.")

    return dest_path


# ── YouTube / Instagram via yt-dlp ────────────────────────────────────────────

async def _ytdlp_download(
    message: Message,
    dl_id: int,
    url: str,
    platform: str,
    quality: str,
    edit,
) -> Path | None:
    try:
        import yt_dlp  # type: ignore
    except ImportError:
        await edit(
            "❌ <b>yt-dlp not installed.</b>\n\n"
            "Add <code>yt-dlp</code> to requirements.txt and redeploy."
        )
        await update_download(dl_id, status=DownloadStatus.failed, error_message="yt-dlp not installed")
        return None

    # ── Quality format mapping ────────────────────────────────────────────────
    # YouTube: yt-dlp format selection with safe fallback chain.
    # The "/" separator means: try first option, fall back to next.
    # We avoid hardcoding ext=mp4 at the outer level because not all videos
    # have an mp4 rendition — yt-dlp merges with ffmpeg when needed.
    if platform == "youtube":
        quality_formats = {
            # Low: smallest available video + audio, merge to mp4
            "low": (
                "worstvideo+worstaudio/worst"
            ),
            # Mid: up to 480p
            "mid": (
                "bestvideo[height<=480]+bestaudio/"
                "best[height<=480]/"
                "bestvideo[height<=480]/best"
            ),
            # High: best available, prefer mp4 container
            "high": (
                "bestvideo[ext=mp4]+bestaudio[ext=m4a]/"
                "bestvideo+bestaudio/"
                "best[ext=mp4]/best"
            ),
        }
    else:
        # Instagram — no meaningful quality tiers, just pick size
        quality_formats = {
            "low":  "worst/worstvideo+worstaudio",
            "mid":  "best[height<=480]/best",
            "high": "best",
        }

    fmt = quality_formats.get(quality, quality_formats["high"])

    unique_id  = uuid.uuid4().hex
    out_tmpl   = str(config.TEMP_DOWNLOAD_DIR / f"{unique_id}.%(ext)s")

    platform_name = "YouTube" if platform == "youtube" else "Instagram"
    quality_label = {"low": "Low", "mid": "Medium", "high": "High (Original)"}.get(quality, quality)

    await edit(
        f"⬇️ <b>Downloading from {platform_name}…</b>\n"
        f"Quality: <b>{quality_label}</b>\n\n"
        f"⏳ Please wait…"
    )

    ydl_opts: dict = {
        "format":              fmt,
        "outtmpl":             out_tmpl,
        "quiet":               True,
        "no_warnings":         True,
        "socket_timeout":      30,
        "retries":             3,
        "fragment_retries":    3,
        "merge_output_format": "mp4",
        "max_filesize":        config.TELEGRAM_MAX_UPLOAD_BYTES,
        # format_sort: prefer higher resolution and mp4 container but do NOT
        # restrict to them — avoids "requested format is not available" error
        "format_sort":         ["res:1080", "ext:mp4:m4a", "fps"],
        "postprocessors": [{
            "key":            "FFmpegVideoConvertor",
            "preferedformat": "mp4",
        }],
        # Respect rate limits
        "sleep_interval":      1,
        "max_sleep_interval":  5,
    }

    # Instagram: support INSTAGRAM_COOKIE env var (Netscape cookie string or file path)
    if platform == "instagram":
        ig_cookie = os.getenv("INSTAGRAM_COOKIE", "").strip()
        ig_cookie_file = os.getenv("INSTAGRAM_COOKIES_FILE", "").strip()
        if ig_cookie_file and os.path.exists(ig_cookie_file):
            ydl_opts["cookiefile"] = ig_cookie_file
            log.info("Instagram: using cookies from file (path redacted)")
        elif ig_cookie:
            # Write cookie string to a temp file (Netscape format expected)
            import tempfile
            cookie_tmp = os.path.join(str(config.TEMP_DOWNLOAD_DIR), f"ig_cookie_{uuid.uuid4().hex}.txt")
            try:
                with open(cookie_tmp, "w") as cf:
                    cf.write(ig_cookie)
                ydl_opts["cookiefile"] = cookie_tmp
                log.info("Instagram: using cookies from INSTAGRAM_COOKIE env var (value redacted)")
            except Exception as ce:
                log.warning(f"Could not write Instagram cookie file: {ce}")
        # Never attempt browser cookie extraction on a server
    # end instagram cookie setup

    loop = asyncio.get_running_loop()

    def _do_download():
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            return ydl.extract_info(url, download=True)

    try:
        info = await asyncio.wait_for(
            loop.run_in_executor(None, _do_download),
            timeout=config.DOWNLOAD_TIMEOUT,
        )
    except asyncio.TimeoutError:
        await edit("❌ <b>Download timed out.</b>\nTry a shorter video or lower quality.")
        await update_download(dl_id, status=DownloadStatus.failed, error_message="Timeout")
        return None
    except yt_dlp.utils.DownloadError as e:
        err_str = str(e)
        # Provide user-friendly messages
        if "login required" in err_str.lower() or "cookies" in err_str.lower():
            if platform == "instagram":
                friendly = (
                    "❌ <b>Instagram requires login for this content.</b>\n\n"
                    "Public Reels without login restriction will work.\n"
                    "Private accounts or login-gated content cannot be downloaded."
                )
            else:
                friendly = "❌ <b>This content requires a login to download.</b>"
        elif "not available" in err_str.lower() or "rate" in err_str.lower():
            friendly = (
                f"❌ <b>{platform_name} blocked the request.</b>\n\n"
                f"This can happen due to rate limiting. Please try again in a few minutes."
            )
        elif "format" in err_str.lower():
            friendly = (
                f"❌ <b>Requested quality not available.</b>\n\n"
                f"Try <b>Low</b> or <b>Medium</b> quality instead."
            )
        elif "private" in err_str.lower():
            friendly = "❌ <b>This content is private or restricted.</b>"
        else:
            short = err_str.split("]")[-1].strip()[:300] if "]" in err_str else err_str[:300]
            friendly = f"❌ <b>Download failed:</b>\n<code>{short}</code>"

        await edit(friendly)
        await update_download(dl_id, status=DownloadStatus.failed, error_message=err_str[:300])
        return None
    except Exception as e:
        await edit(f"❌ <b>Unexpected error:</b>\n<code>{str(e)[:200]}</code>")
        await update_download(dl_id, status=DownloadStatus.failed, error_message=str(e)[:200])
        return None

    # Find downloaded file
    dest_path = None
    for f in sorted(config.TEMP_DOWNLOAD_DIR.iterdir(), key=lambda x: x.stat().st_mtime, reverse=True):
        if f.name.startswith(unique_id) and f.is_file():
            dest_path = f
            break

    if not dest_path or not dest_path.exists() or dest_path.stat().st_size == 0:
        await edit("❌ <b>Download produced no output file.</b>\nTry a different quality.")
        await update_download(dl_id, status=DownloadStatus.failed, error_message="No output file")
        return None

    # Telegram size check
    file_sz = dest_path.stat().st_size
    if file_sz > config.TELEGRAM_MAX_UPLOAD_BYTES:
        delete_file_safe(dest_path)
        await edit(
            f"❌ <b>File too large for Telegram (50 MB limit).</b>\n"
            f"Size: <code>{_format_size(file_sz)}</code>\n\n"
            f"Try <b>Low</b> or <b>Medium</b> quality."
        )
        await update_download(dl_id, status=DownloadStatus.failed, error_message="Exceeds Telegram limit")
        return None

    title = (info.get("title") or "video") if info else "video"
    await update_download(dl_id, file_name=f"{title}.mp4", file_size=file_sz)

    # Clean up temp Instagram cookie file (redacts credentials from disk)
    cookie_tmp_path = ydl_opts.get("cookiefile", "")
    if cookie_tmp_path and "ig_cookie_" in cookie_tmp_path:
        delete_file_safe(Path(cookie_tmp_path))

    return dest_path


# ── Telegram upload ───────────────────────────────────────────────────────────

async def _upload_file(
    bot: Bot,
    message: Message,
    dest_path: Path,
    platform: str,
) -> None:
    size_str = _format_size(dest_path.stat().st_size)
    file_input = FSInputFile(str(dest_path), filename=dest_path.name)
    caption = f"📄 <b>{dest_path.name}</b>\n📦 {size_str}"

    ext = dest_path.suffix.lower()
    video_exts = {".mp4", ".mkv", ".avi", ".mov", ".webm"}
    audio_exts = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
    photo_exts = {".jpg", ".jpeg", ".png", ".webp"}

    if ext in video_exts or platform in ("youtube", "instagram"):
        await message.answer_video(
            file_input,
            caption=caption,
            parse_mode="HTML",
            supports_streaming=True,
        )
    elif ext in audio_exts:
        await message.answer_audio(file_input, caption=caption, parse_mode="HTML")
    elif ext in photo_exts:
        await message.answer_photo(file_input, caption=caption, parse_mode="HTML")
    else:
        await message.answer_document(file_input, caption=caption, parse_mode="HTML")
