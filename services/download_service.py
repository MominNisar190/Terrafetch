"""
TerraFetch – Download queue and tracking service.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select, and_

import config
from database.database import get_session
from database.models import Download, DownloadStatus
from utils.logger import get_logger

log = get_logger(__name__)

# Semaphores are created lazily inside the running event loop (required Python 3.10+)
_global_semaphore: Optional[asyncio.Semaphore] = None
_user_semaphores: dict[int, asyncio.Semaphore] = {}


def get_global_semaphore() -> asyncio.Semaphore:
    global _global_semaphore
    if _global_semaphore is None:
        _global_semaphore = asyncio.Semaphore(config.MAX_CONCURRENT_DOWNLOADS)
    return _global_semaphore


def get_user_semaphore(user_id: int) -> asyncio.Semaphore:
    if user_id not in _user_semaphores:
        _user_semaphores[user_id] = asyncio.Semaphore(config.PER_USER_CONCURRENT_DOWNLOADS)
    return _user_semaphores[user_id]


async def create_download_record(
    telegram_user_id: int,
    provider: str,
    original_url: str,
) -> Download:
    async with get_session() as session:
        dl = Download(
            telegram_user_id=telegram_user_id,
            provider=provider,
            original_url=original_url,
            status=DownloadStatus.queued,
        )
        session.add(dl)
        await session.flush()
        return dl


async def update_download(
    download_id: int,
    status: DownloadStatus | None = None,
    file_name: str | None = None,
    file_size: int | None = None,
    error_message: str | None = None,
    completed: bool = False,
) -> None:
    async with get_session() as session:
        result = await session.execute(
            select(Download).where(Download.id == download_id)
        )
        dl = result.scalar_one_or_none()
        if not dl:
            return
        if status is not None:
            dl.status = status
        if file_name is not None:
            dl.file_name = file_name
        if file_size is not None:
            dl.file_size = file_size
        if error_message is not None:
            dl.error_message = error_message
        if completed:
            dl.completed_at = datetime.now(timezone.utc)


async def get_active_downloads_count(telegram_user_id: int) -> int:
    from sqlalchemy import func
    async with get_session() as session:
        result = await session.execute(
            select(func.count()).select_from(Download).where(
                and_(
                    Download.telegram_user_id == telegram_user_id,
                    Download.status.in_([
                        DownloadStatus.queued,
                        DownloadStatus.downloading,
                        DownloadStatus.uploading,
                    ]),
                )
            )
        )
        return result.scalar_one()


async def get_user_download_history(telegram_user_id: int, limit: int = 10) -> list[Download]:
    async with get_session() as session:
        result = await session.execute(
            select(Download)
            .where(Download.telegram_user_id == telegram_user_id)
            .order_by(Download.created_at.desc())
            .limit(limit)
        )
        return list(result.scalars().all())


async def get_all_downloads(limit: int = 50, offset: int = 0) -> list[Download]:
    async with get_session() as session:
        result = await session.execute(
            select(Download).order_by(Download.created_at.desc()).limit(limit).offset(offset)
        )
        return list(result.scalars().all())


async def download_stats() -> dict:
    from sqlalchemy import func
    async with get_session() as session:
        total = (await session.execute(
            select(func.count()).select_from(Download)
        )).scalar_one()
        completed = (await session.execute(
            select(func.count()).select_from(Download).where(Download.status == DownloadStatus.completed)
        )).scalar_one()
        failed = (await session.execute(
            select(func.count()).select_from(Download).where(Download.status == DownloadStatus.failed)
        )).scalar_one()
        return {"total": total, "completed": completed, "failed": failed}
