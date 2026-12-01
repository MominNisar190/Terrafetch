"""
TerraFetch – Tests: download service, URL validation, cleanup, provider detection.
"""
from __future__ import annotations

import asyncio
import os
import tempfile
from pathlib import Path

import pytest

from utils.validators import detect_provider, is_valid_provider_url, normalise_url
from utils.security import sanitise_filename


# ── URL detection ─────────────────────────────────────────────────────────────

def test_detect_terabox():
    urls = [
        "https://terabox.com/s/1AbCdEfGh",
        "https://www.terabox.com/s/XYZXYZ123",
        "https://1024tera.com/s/ABCD1234",
        "https://teraboxapp.com/s/fooBarBaz",
    ]
    for url in urls:
        assert detect_provider(url) == "terabox", f"Expected terabox for {url}"


def test_detect_terashare():
    urls = [
        "https://terashare.co/f/abc123",
        "https://terashare.me/s/XYZXYZ",
        "https://terashare.co/d/foobar",
    ]
    for url in urls:
        assert detect_provider(url) == "terashare", f"Expected terashare for {url}"


def test_detect_unknown():
    unknown = [
        "https://google.com/s/abc",
        "https://dropbox.com/sh/xyz",
        "https://drive.google.com/file/d/xyz",
        "not-a-url-at-all",
    ]
    for url in unknown:
        assert detect_provider(url) is None, f"Expected None for {url}"


def test_valid_provider_url():
    assert is_valid_provider_url("https://terabox.com/s/abcdef123")
    assert is_valid_provider_url("https://terashare.co/f/xyz789")
    assert not is_valid_provider_url("https://google.com/something")
    assert not is_valid_provider_url("https://terabox.com/file/123")  # /file/ not /s/


def test_normalise_url():
    assert normalise_url("terabox.com/s/abc") == "https://terabox.com/s/abc"
    assert normalise_url("https://terabox.com/s/abc") == "https://terabox.com/s/abc"
    assert normalise_url("  https://terabox.com/s/abc  ") == "https://terabox.com/s/abc"


# ── Filename safety ───────────────────────────────────────────────────────────

def test_path_traversal_in_filename():
    result = sanitise_filename("../../etc/passwd")
    assert ".." not in result
    assert "/" not in result
    assert "\\" not in result
    assert result  # non-empty


def test_normal_filename_preserved():
    assert sanitise_filename("video_file.mp4") == "video_file.mp4"
    assert sanitise_filename("My Document (2024).pdf") == "My_Document_2024.pdf"


def test_empty_filename_fallback():
    assert sanitise_filename("") == "download"
    assert sanitise_filename("   ") == "download"


# ── Cleanup service ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_cleanup_removes_old_files(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "TEMP_DOWNLOAD_DIR", tmp_path)

    import time
    # Create a "new" file (should be kept)
    new_file = tmp_path / "new_file.mp4"
    new_file.write_bytes(b"data")

    # Create an "old" file by backdating its mtime
    old_file = tmp_path / "old_file.mp4"
    old_file.write_bytes(b"old data")
    old_time = time.time() - 7200  # 2 hours ago
    os.utime(old_file, (old_time, old_time))

    from services.cleanup_service import cleanup_temp_files, MAX_TEMP_AGE_SECONDS
    deleted = await cleanup_temp_files()

    assert deleted == 1
    assert not old_file.exists()
    assert new_file.exists()


def test_has_enough_space(tmp_path, monkeypatch):
    import config
    monkeypatch.setattr(config, "TEMP_DOWNLOAD_DIR", tmp_path)

    from services.cleanup_service import has_enough_space
    # Asking for 1 byte should always succeed on any sane system
    assert has_enough_space(1)
    # Asking for more than the planet's storage should fail
    assert not has_enough_space(10 ** 18)


def test_delete_file_safe(tmp_path):
    from services.cleanup_service import delete_file_safe
    f = tmp_path / "test.txt"
    f.write_text("hello")
    assert f.exists()
    delete_file_safe(f)
    assert not f.exists()
    # Calling again on non-existent file should not raise
    delete_file_safe(f)


# ── Provider registry ─────────────────────────────────────────────────────────

def test_provider_registry_terabox():
    from providers import get_provider
    p = get_provider("https://terabox.com/s/abcdef")
    assert p is not None
    assert p.name == "terabox"


def test_provider_registry_terashare():
    from providers import get_provider
    p = get_provider("https://terashare.co/f/xyz123")
    assert p is not None
    assert p.name == "terashare"


def test_provider_registry_unknown():
    from providers import get_provider
    p = get_provider("https://google.com/file/xyz")
    assert p is None


# ── Download record creation ──────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_download_record_lifecycle(tmp_path):
    import config as cfg
    cfg.DATABASE_URL = f"sqlite+aiosqlite:///{tmp_path}/dl_test.db"
    cfg.OWNER_TELEGRAM_IDS = [999]

    from database import models
    from sqlalchemy.ext.asyncio import create_async_engine
    engine = create_async_engine(cfg.DATABASE_URL, future=True, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(models.Base.metadata.create_all)

    from database.database import AsyncSessionLocal
    AsyncSessionLocal.configure(bind=engine)

    from services.user_service import get_or_create_user
    from services.download_service import (
        create_download_record, update_download,
        get_user_download_history, download_stats,
    )
    from database.models import DownloadStatus

    await get_or_create_user(3001, "dluser", "DLUser")

    # Create record
    dl = await create_download_record(3001, "terabox", "https://terabox.com/s/test")
    assert dl.id is not None
    assert dl.status == DownloadStatus.queued

    # Update to downloading
    await update_download(dl.id, status=DownloadStatus.downloading, file_name="test.mp4", file_size=1024 * 1024)

    # Update to completed
    await update_download(dl.id, status=DownloadStatus.completed, completed=True)

    # Check history
    history = await get_user_download_history(3001, limit=5)
    assert len(history) == 1
    assert history[0].status == DownloadStatus.completed
    assert history[0].file_name == "test.mp4"

    # Stats
    stats = await download_stats()
    assert stats["completed"] == 1
    assert stats["total"] == 1

    await engine.dispose()
