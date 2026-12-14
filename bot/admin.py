"""Админ-панель. Роутер доступен только тем, кто указан в ADMIN_IDS."""

import asyncio
import logging
import time

from aiogram import Bot, F, Router
from aiogram.exceptions import TelegramAPIError, TelegramForbiddenError, TelegramRetryAfter
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot.access import close_expired
from bot.config import Config
from bot.db import Database
from bot.keyboards import admin_keyboard, confirm_keyboard
from bot.user import format_date

log = logging.getLogger(__name__)
router = Router(name="admin")


def is_admin(event: TelegramObject, config: Config) -> bool:
    return event.from_user is not None and event.from_user.id in config.admin_ids


router.message.filter(F.chat.type == "private", is_admin)
router.callback_query.filter(is_admin)


class Broadcast(StatesGroup):
    message = State()
    confirm = State()


@router.message(Command("admin"))
async def panel(message: Message, state: FSMContext) -> None:
    await state.clear()
    await message.answer("Админ-панель", reply_markup=admin_keyboard())


@router.callback_query(F.data == "admin:stats")
async def stats(callback: CallbackQuery, bot: Bot, db: Database) -> None:
    row = await db.stats(int(time.time()))
    await callback.answer()
    await bot.send_message(
        callback.from_user.id,
        f"Пользователей: {row['users']}\n"
        f"Активных подписок: {row['active']}\n"
        f"Оплат: {row['paid']}\n"
        f"Сумма: {row['income']} ₽",
    )


@router.callback_query(F.data == "admin:list")
async def subscribers(callback: CallbackQuery, bot: Bot, db: Database) -> None:
    rows = await db.subscribers(int(time.time()))
    await callback.answer()
    lines = [f"{row['name']}: до {format_date(row['expires_at'])}" for row in rows]
    await bot.send_message(callback.from_user.id, "\n".join(lines) or "Активных подписок нет.")


@router.callback_query(F.data == "admin:expire")
async def expire_mine(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    now = int(time.time())
    if not await db.expire_now(callback.from_user.id, now):
        await callback.answer("У тебя нет активной подписки", show_alert=True)
        return
    await callback.answer()
    await close_expired(bot, db, config, now)


@router.callback_query(F.data == "admin:broadcast")
async def broadcast_start(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.set_state(Broadcast.message)
    await callback.answer()
    await bot.send_message(callback.from_user.id, "Пришли сообщение для рассылки. Отмена: /admin")


@router.message(Broadcast.message)
async def broadcast_preview(message: Message, state: FSMContext, db: Database) -> None:
    await state.update_data(message_id=message.message_id)
    await state.set_state(Broadcast.confirm)
    count = len(await db.recipients())
    await message.reply(
        f"Отправить это сообщение? Получателей: {count}", reply_markup=confirm_keyboard()
    )


@router.callback_query(F.data == "broadcast:cancel")
async def broadcast_cancel(callback: CallbackQuery, bot: Bot, state: FSMContext) -> None:
    await state.clear()
    await callback.answer()
    await bot.send_message(callback.from_user.id, "Рассылка отменена.")


@router.callback_query(F.data == "broadcast:send", Broadcast.confirm)
async def broadcast_send(
    callback: CallbackQuery, bot: Bot, db: Database, state: FSMContext
) -> None:
    message_id = (await state.get_data())["message_id"]
    # Состояние сбрасывается до отправки, чтобы второе нажатие не запустило рассылку снова.
    await state.clear()
    await callback.answer()
    admin_id = callback.from_user.id
    sent = 0
    recipients = await db.recipients()
    for user_id in recipients:
        sent += await deliver(bot, db, user_id, admin_id, message_id)
        await asyncio.sleep(0.05)
    await bot.send_message(admin_id, f"Доставлено: {sent} из {len(recipients)}")


async def deliver(bot: Bot, db: Database, user_id: int, from_chat: int, message_id: int) -> bool:
    for _ in range(3):
        try:
            await bot.copy_message(user_id, from_chat, message_id)
            return True
        except TelegramRetryAfter as error:
            await asyncio.sleep(error.retry_after)
        except TelegramForbiddenError:
            await db.mark_blocked(user_id)
            return False
        except TelegramAPIError:
            log.exception("Не удалось отправить сообщение %s", user_id)
            return False
    return False
