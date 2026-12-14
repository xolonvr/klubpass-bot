from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup


def _rows(*buttons: tuple[str, str]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data)] for text, data in buttons
        ]
    )


def buy_keyboard(price: int) -> InlineKeyboardMarkup:
    return _rows((f"Оформить подписку за {price} ₽", "buy"), ("Моя подписка", "status"))


def pay_keyboard(payment_id: int) -> InlineKeyboardMarkup:
    return _rows(("Оплатить (тест)", f"pay:{payment_id}"))


def status_keyboard() -> InlineKeyboardMarkup:
    return _rows(("Моя подписка", "status"))


def admin_keyboard() -> InlineKeyboardMarkup:
    return _rows(
        ("Статистика", "admin:stats"),
        ("Подписчики", "admin:list"),
        ("Рассылка", "admin:broadcast"),
        ("Завершить мою подписку (демо)", "admin:expire"),
    )


def confirm_keyboard() -> InlineKeyboardMarkup:
    return _rows(("Отправить всем", "broadcast:send"), ("Отмена", "broadcast:cancel"))
