"""
TerraFetch – Temporary file cleanup service.
"""
from __future__ import annotations

import asyncio
import os
import shutil
import time
from pathlib import Path

import config
from utils.logger import get_logger

log = get_logger(__name__)

# Max age in seconds before an orphaned temp file is deleted (1 hour)
MAX_TEMP_AGE_SECONDS = 3600


async def cleanup_temp_files() -> int:
    """Delete temp files older than MAX_TEMP_AGE_SECONDS. Returns count deleted."""
    deleted = 0
    now = time.time()
    temp_dir = config.TEMP_DOWNLOAD_DIR

    if not temp_dir.exists():
        return 0

    for item in temp_dir.iterdir():
        try:
            age = now - item.stat().st_mtime
            if age > MAX_TEMP_AGE_SECONDS:
                if item.is_file():
                    item.unlink()
                elif item.is_dir():
                    shutil.rmtree(item, ignore_errors=True)
                deleted += 1
                log.debug(f"Cleaned up temp file: {item.name}")
        except Exception as e:
            log.warning(f"Could not clean up {item}: {e}")

    if deleted:
        log.info(f"Cleanup: removed {deleted} temp file(s).")
    return deleted


def delete_file_safe(path: Path | str) -> None:
    """Safely delete a single file, ignoring errors."""
    try:
        p = Path(path)
        if p.exists():
            p.unlink()
    except Exception as e:
        log.warning(f"Could not delete {path}: {e}")


def get_free_disk_space() -> int:
    """Return free disk space in bytes for the temp download directory."""
    try:
        stat = shutil.disk_usage(config.TEMP_DOWNLOAD_DIR)
        return stat.free
    except Exception:
        return 0


def has_enough_space(required_bytes: int, margin: float = 1.1) -> bool:
    """Return True if there is enough free disk space (with 10% margin)."""
    free = get_free_disk_space()
    return free >= int(required_bytes * margin)


async def periodic_cleanup(interval_seconds: int = 600) -> None:
    """Background task: runs cleanup every `interval_seconds`."""
    while True:
        await asyncio.sleep(interval_seconds)
        await cleanup_temp_files()
