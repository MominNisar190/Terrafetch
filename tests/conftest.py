"""
TerraFetch – Test configuration.
Sets dummy environment before any module imports config.
"""
import os
import pytest

# Set required env vars before config module loads
os.environ.setdefault("BOT_TOKEN", "1234567890:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
os.environ.setdefault("OWNER_TELEGRAM_IDS", "999")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
