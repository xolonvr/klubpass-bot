"""Запуск: python -m bot"""

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher

from bot import admin, user
from bot.access import check_group, expiry_loop
from bot.config import Config, load_config
from bot.db import Database


def build_dispatcher(db: Database, config: Config) -> Dispatcher:
    dispatcher = Dispatcher(db=db, config=config)
    dispatcher.include_routers(admin.router, user.router, user.group_router)
    return dispatcher


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = load_config()
    db = Database(config.db_path)
    await db.connect()
    bot = Bot(config.token)
    dispatcher = build_dispatcher(db, config)
    await check_group(bot, config)
    checker = asyncio.create_task(expiry_loop(bot, db, config))
    try:
        await dispatcher.start_polling(bot, allowed_updates=dispatcher.resolve_used_update_types())
    finally:
        checker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await checker
        await db.close()


if __name__ == "__main__":
    asyncio.run(main())
