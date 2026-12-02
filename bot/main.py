"""
TerraFetch – Bot main: router registration and startup.
"""
from __future__ import annotations

import asyncio

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage

import config
from bot.middlewares.auth_middleware import AuthMiddleware
from bot.handlers import start_handler, payment_handler, redeem_handler, download_handler
from bot.handlers import master_key_handler
from admin import telegram_admin
from utils.logger import get_logger, setup_logging
from database.database import init_db
from services.cleanup_service import periodic_cleanup

log = get_logger(__name__)


async def on_startup(bot: Bot) -> None:
    log.info(f"TerraFetch v{config.VERSION} starting up…")
    # Delete any existing webhook and drop stale updates to prevent
    # TelegramConflictError when redeploying or restarting on Railway.
    await bot.delete_webhook(drop_pending_updates=True)
    log.info("Webhook cleared, pending updates dropped.")
    await init_db()
    log.info("Database ready.")
    me = await bot.get_me()
    log.info(f"Bot: @{me.username} (ID: {me.id})")


async def on_shutdown(bot: Bot) -> None:
    log.info("Bot shutting down…")
    await bot.session.close()


def build_dispatcher() -> Dispatcher:
    dp = Dispatcher(storage=MemoryStorage())

    # Middleware (runs on every update)
    dp.message.middleware(AuthMiddleware())
    dp.callback_query.middleware(AuthMiddleware())

    # Routers – master key first, then admin, then user handlers
    dp.include_router(master_key_handler.router)
    dp.include_router(telegram_admin.router)
    dp.include_router(start_handler.router)
    dp.include_router(payment_handler.router)
    dp.include_router(redeem_handler.router)
    dp.include_router(download_handler.router)

    dp.startup.register(on_startup)
    dp.shutdown.register(on_shutdown)

    return dp


async def run_polling() -> None:
    setup_logging(config.LOG_LEVEL, config.LOG_FILE)

    bot = Bot(
        token=config.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher()

    log.info("Starting long-polling…")
    # Use asyncio.create_task (not deprecated get_event_loop) for background cleanup
    async def _start_cleanup():
        asyncio.create_task(periodic_cleanup(600))

    dp.startup.register(lambda bot: _start_cleanup())

    # drop_pending_updates=True: discard any updates queued while the bot was offline.
    # This prevents processing stale callbacks and ensures a clean restart.
    await dp.start_polling(
        bot,
        allowed_updates=dp.resolve_used_update_types(),
        drop_pending_updates=True,
    )


async def run_webhook() -> None:
    """Run with aiohttp webhook server (production mode)."""
    from aiohttp import web
    from aiogram.webhook.aiohttp_server import SimpleRequestHandler, setup_application
    from payments.razorpay import razorpay_webhook_handler

    setup_logging(config.LOG_LEVEL, config.LOG_FILE)

    bot = Bot(
        token=config.BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = build_dispatcher()

    asyncio.create_task(periodic_cleanup(600))

    # Set webhook
    await bot.set_webhook(
        url=f"{config.WEBHOOK_URL}{config.WEBHOOK_PATH}",
        allowed_updates=dp.resolve_used_update_types(),
    )
    log.info(f"Webhook set: {config.WEBHOOK_URL}{config.WEBHOOK_PATH}")

    app = web.Application()
    app["bot"] = bot

    # Telegram updates handler
    SimpleRequestHandler(dispatcher=dp, bot=bot).register(app, path=config.WEBHOOK_PATH)

    # Razorpay webhook
    app.router.add_post("/razorpay_webhook", razorpay_webhook_handler)

    setup_application(app, dp, bot=bot)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, config.WEBAPP_HOST, config.WEBAPP_PORT)
    await site.start()
    log.info(f"Webhook server listening on {config.WEBAPP_HOST}:{config.WEBAPP_PORT}")

    # Keep running
    await asyncio.Event().wait()
