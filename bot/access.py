"""Доступ в закрытую группу и закрытие истёкших подписок."""

import asyncio
import logging
import time

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError, TelegramBadRequest, TelegramForbiddenError

from bot.config import Config
from bot.db import Database
from bot.keyboards import buy_keyboard

log = logging.getLogger(__name__)
CHECK_EVERY = 60


async def check_group(bot: Bot, config: Config) -> None:
    """При запуске пишет в лог, если GROUP_ID неверный или боту не хватает прав."""
    if not config.group_id:
        log.info("GROUP_ID не задан, бот работает без группы")
        return
    try:
        member = await bot.get_chat_member(config.group_id, bot.id)
    except TelegramAPIError as error:
        log.error("Группа %s недоступна: %s", config.group_id, error)
        return
    if not (
        getattr(member, "can_invite_users", False)
        and getattr(member, "can_restrict_members", False)
    ):
        log.error("Сделай бота администратором с правами приглашать и блокировать участников")


async def group_text(bot: Bot, config: Config) -> str:
    """Текст со ссылкой. Ссылка ведёт на заявку, бот сам проверит подписку."""
    if not config.group_id:
        return ""
    try:
        link = await bot.create_chat_invite_link(config.group_id, creates_join_request=True)
    except TelegramAPIError as error:
        # Оплата уже учтена, поэтому пользователь должен получить ответ в любом случае.
        log.error("Не удалось создать ссылку в группу %s: %s", config.group_id, error)
        return (
            "\n\nСсылку в группу создать не получилось. "
            "Подписка сохранена, нажми «Моя подписка» чуть позже."
        )
    return f"\n\nВступить в группу: {link.invite_link}"


async def remove_from_group(bot: Bot, group_id: int, user_id: int) -> None:
    """Бан и сразу разбан: человек удалён, но сможет вернуться после оплаты."""
    try:
        await bot.ban_chat_member(group_id, user_id)
    except TelegramBadRequest as error:
        # Например, это администратор группы. Повторять запрос бесполезно.
        log.warning("Не получилось удалить %s из группы: %s", user_id, error)
        return
    try:
        await bot.unban_chat_member(group_id, user_id, only_if_banned=True)
    except TelegramBadRequest as error:
        # В обычной группе разбан не нужен и не поддерживается.
        log.info("Разбан %s пропущен: %s", user_id, error)


async def close_expired(bot: Bot, db: Database, config: Config, now: int | None = None) -> int:
    """Закрывает истёкшие подписки и возвращает их число."""
    now = int(time.time()) if now is None else now
    closed = 0
    for user_id in await db.due(now):
        try:
            if config.group_id:
                await remove_from_group(bot, config.group_id, user_id)
        except TelegramAPIError:
            # Подписка остаётся открытой, следующая проверка попробует ещё раз.
            log.exception("Ошибка Telegram при удалении %s", user_id)
            continue

        if not await db.close_subscription(user_id, now):
            continue
        closed += 1
        try:
            await bot.send_message(
                user_id,
                "Подписка закончилась, доступ в группу закрыт. Продлить можно в любой момент.",
                reply_markup=buy_keyboard(config.price),
            )
        except TelegramForbiddenError:
            await db.mark_blocked(user_id)
        except TelegramAPIError:
            log.exception("Не удалось уведомить %s", user_id)
    return closed


async def expiry_loop(bot: Bot, db: Database, config: Config) -> None:
    while True:
        try:
            await close_expired(bot, db, config)
        except Exception:
            log.exception("Проверка подписок завершилась с ошибкой")
        await asyncio.sleep(CHECK_EVERY)
