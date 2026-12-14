"""Команды и кнопки для пользователей."""

import time
from datetime import UTC, datetime, timedelta, timezone

from aiogram import Bot, F, Router
from aiogram.filters import Command, CommandStart
from aiogram.types import CallbackQuery, ChatJoinRequest, Message

from bot.access import group_text
from bot.config import Config
from bot.db import Database
from bot.keyboards import buy_keyboard, pay_keyboard, status_keyboard

router = Router(name="user")
router.message.filter(F.chat.type == "private")
group_router = Router(name="group")
group_router.message.filter(F.chat.type.in_({"group", "supergroup"}))

LOCAL_TIME = timezone(timedelta(hours=5))


def format_date(timestamp: int) -> str:
    return datetime.fromtimestamp(timestamp, UTC).astimezone(LOCAL_TIME).strftime("%d.%m.%Y %H:%M")


@router.message(CommandStart())
async def start(message: Message, db: Database, config: Config) -> None:
    await db.save_user(message.from_user.id, message.from_user.full_name)
    await message.answer(
        "Привет! Это демо-бот с подпиской на закрытую группу.\n\n"
        f"Подписка на {config.days} дн. стоит {config.price} ₽. "
        "Оплата тестовая, деньги не списываются.",
        reply_markup=buy_keyboard(config.price),
    )


@router.message(Command("id"))
async def show_id(message: Message) -> None:
    await message.answer(f"Твой Telegram ID: {message.from_user.id}")


@group_router.message(Command("id"))
async def show_group_id(message: Message, config: Config) -> None:
    if message.from_user and message.from_user.id in config.admin_ids:
        await message.answer(f"GROUP_ID={message.chat.id}")


@router.callback_query(F.data == "buy")
async def buy(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    user = callback.from_user
    await db.save_user(user.id, user.full_name)
    payment_id = await db.create_payment(user.id, config.price, int(time.time()))
    await callback.answer()
    await bot.send_message(
        user.id,
        f"Счёт №{payment_id} на {config.price} ₽.\nЭто тестовая оплата.",
        reply_markup=pay_keyboard(payment_id),
    )


@router.callback_query(F.data.regexp(r"^pay:\d+$"))
async def pay(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    user_id = callback.from_user.id
    payment_id = int(callback.data.split(":")[1])
    expires_at = await db.confirm_payment(payment_id, user_id, config.days, int(time.time()))
    if expires_at is None:
        await callback.answer("Этот счёт уже оплачен или недоступен", show_alert=True)
        return

    await callback.answer("Оплата прошла")
    text = f"Готово! Подписка действует до {format_date(expires_at)}."
    text += await group_text(bot, config)
    await bot.send_message(user_id, text, reply_markup=status_keyboard())


@router.callback_query(F.data == "status")
async def status(callback: CallbackQuery, bot: Bot, db: Database, config: Config) -> None:
    user_id = callback.from_user.id
    expires_at = await db.active_until(user_id, int(time.time()))
    await callback.answer()
    if expires_at is None:
        await bot.send_message(
            user_id, "Активной подписки нет.", reply_markup=buy_keyboard(config.price)
        )
        return
    text = f"Подписка действует до {format_date(expires_at)}."
    text += await group_text(bot, config)
    await bot.send_message(user_id, text, reply_markup=status_keyboard())


@router.chat_join_request()
async def join_request(request: ChatJoinRequest, db: Database, config: Config) -> None:
    if request.chat.id != config.group_id:
        return
    if await db.active_until(request.from_user.id, int(time.time())):
        await request.approve()
    else:
        await request.decline()
