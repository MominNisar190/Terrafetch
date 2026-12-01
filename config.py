"""
TerraFetch – Central configuration
Reads from environment variables / .env file.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import List

from dotenv import load_dotenv

# Load .env from project root
load_dotenv(Path(__file__).parent / ".env")


def _require(key: str) -> str:
    val = os.getenv(key, "").strip()
    if not val:
        print(f"[CONFIG ERROR] Required environment variable '{key}' is not set.")
        print("Copy .env.example to .env and fill in all required values.")
        sys.exit(1)
    return val


def _optional(key: str, default: str = "") -> str:
    return os.getenv(key, default).strip()


def _int(key: str, default: int) -> int:
    try:
        return int(os.getenv(key, str(default)))
    except ValueError:
        return default


# ── Telegram ──────────────────────────────────────────────────────────────────
BOT_TOKEN: str = _require("BOT_TOKEN")

_raw_owner_ids = _optional("OWNER_TELEGRAM_IDS", "")
OWNER_TELEGRAM_IDS: List[int] = [
    int(x.strip()) for x in _raw_owner_ids.split(",") if x.strip().isdigit()
]
if not OWNER_TELEGRAM_IDS:
    print("[CONFIG ERROR] OWNER_TELEGRAM_IDS must contain at least one numeric Telegram user ID.")
    sys.exit(1)

# ── Database ──────────────────────────────────────────────────────────────────
DATABASE_URL: str = _optional(
    "DATABASE_URL", "sqlite+aiosqlite:///./terrafetch.db"
)

# ── Razorpay ──────────────────────────────────────────────────────────────────
RAZORPAY_KEY_ID: str = _optional("RAZORPAY_KEY_ID")
RAZORPAY_KEY_SECRET: str = _optional("RAZORPAY_KEY_SECRET")
RAZORPAY_WEBHOOK_SECRET: str = _optional("RAZORPAY_WEBHOOK_SECRET")
RAZORPAY_ENABLED: bool = bool(RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET)

# ── Manual UPI ────────────────────────────────────────────────────────────────
UPI_ID: str = _optional("UPI_ID")
UPI_QR_PATH: str = _optional("UPI_QR_PATH")
UPI_ENABLED: bool = bool(UPI_ID)

# ── Support ───────────────────────────────────────────────────────────────────
SUPPORT_USERNAME: str = _optional("SUPPORT_USERNAME", "support")

# ── Download ──────────────────────────────────────────────────────────────────
MAX_DOWNLOAD_SIZE: int = _int("MAX_DOWNLOAD_SIZE", 2 * 1024 * 1024 * 1024)  # 2 GB
MAX_CONCURRENT_DOWNLOADS: int = _int("MAX_CONCURRENT_DOWNLOADS", 5)
PER_USER_CONCURRENT_DOWNLOADS: int = _int("PER_USER_CONCURRENT_DOWNLOADS", 1)
DOWNLOAD_TIMEOUT: int = _int("DOWNLOAD_TIMEOUT", 600)
TEMP_DOWNLOAD_DIR: Path = Path(_optional("TEMP_DOWNLOAD_DIR", "./temp_downloads"))
TEMP_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)

# Telegram's hard upload limit for bots (50 MB via sendDocument, 2 GB via Bot API local server)
TELEGRAM_MAX_UPLOAD_BYTES: int = 50 * 1024 * 1024  # 50 MB default Bot API

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_LEVEL: str = _optional("LOG_LEVEL", "INFO").upper()
LOG_FILE: str = _optional("LOG_FILE", "./logs/terrafetch.log")

# ── Webhook ───────────────────────────────────────────────────────────────────
WEBHOOK_URL: str = _optional("WEBHOOK_URL")
WEBHOOK_PATH: str = _optional("WEBHOOK_PATH", "/webhook")
WEBAPP_HOST: str = _optional("WEBAPP_HOST", "0.0.0.0")
WEBAPP_PORT: int = _int("WEBAPP_PORT", 8080)
USE_WEBHOOK: bool = bool(WEBHOOK_URL)

# ── Default Plan Prices ───────────────────────────────────────────────────────
DEFAULT_DAILY_PLAN_PRICE: int = _int("DEFAULT_DAILY_PLAN_PRICE", 9)
DEFAULT_MONTHLY_PLAN_PRICE: int = _int("DEFAULT_MONTHLY_PLAN_PRICE", 90)

# ── Misc ──────────────────────────────────────────────────────────────────────
BOT_NAME: str = "TerraFetch"
VERSION: str = "1.0.0"

# Supported file extensions (used for display / type routing)
SUPPORTED_EXTENSIONS = {
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm"},
    "audio": {".mp3", ".wav", ".m4a", ".ogg", ".flac"},
    "photo": {".jpg", ".jpeg", ".png", ".webp", ".gif"},
    "archive": {".zip", ".rar", ".7z", ".tar", ".gz"},
    "document": {".pdf", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".txt"},
}
