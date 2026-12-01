"""
TerraFetch – Entry point.
Run:  python run.py
"""
import asyncio
import sys

import config
from utils.logger import setup_logging

setup_logging(config.LOG_LEVEL, config.LOG_FILE)

if __name__ == "__main__":
    from bot.main import run_polling, run_webhook

    if config.USE_WEBHOOK:
        asyncio.run(run_webhook())
    else:
        asyncio.run(run_polling())
