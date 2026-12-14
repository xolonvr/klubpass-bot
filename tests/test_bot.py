import time

from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError
from aiogram.methods import (
    AnswerCallbackQuery,
    ApproveChatJoinRequest,
    BanChatMember,
    CopyMessage,
    CreateChatInviteLink,
    DeclineChatJoinRequest,
    SendMessage,
    UnbanChatMember,
)
from conftest import ADMIN, CONFIG, GROUP, STRANGER, USER

from bot.access import close_expired
from bot.db import DAY

LATER = int(time.time()) + 31 * DAY


async def subscribe(app, user_id):
    await app.text(user_id, "/start")
    await app.press(user_id, "buy")
    button = app.telegram.of(SendMessage)[-1].reply_markup.inline_keyboard[0][0]
    await app.press(user_id, button.callback_data)
    return button.callback_data


async def test_purchase_gives_link(app):
    await subscribe(app, USER)
    assert "Подписка действует до" in app.texts(USER)[-1]
    assert "https://t.me/+test" in app.texts(USER)[-1]


async def test_payment_is_confirmed_when_group_is_unavailable(app):
    app.telegram.errors[CreateChatInviteLink, GROUP] = TelegramBadRequest
    await subscribe(app, USER)
    assert "Подписка действует до" in app.texts(USER)[-1]
    assert "Ссылку в группу создать не получилось" in app.texts(USER)[-1]

    app.telegram.errors.clear()
    await app.press(USER, "status")
    assert "https://t.me/+test" in app.texts(USER)[-1]


async def test_group_id_is_shown_only_to_admin(app):
    await app.group_text(STRANGER, "/id")
    assert app.texts(GROUP) == []
    await app.group_text(ADMIN, "/id")
    assert app.texts(GROUP) == [f"GROUP_ID={GROUP}"]


async def test_basic_group_without_unban(app):
    await subscribe(app, USER)
    app.telegram.errors[UnbanChatMember, USER] = TelegramBadRequest
    assert await close_expired(app.bot, app.db, CONFIG, LATER) == 1


async def test_second_click_on_paid_bill(app):
    bill = await subscribe(app, USER)
    sent = len(app.texts(USER))
    await app.press(USER, bill)
    assert len(app.texts(USER)) == sent
    assert "уже оплачен" in app.telegram.of(AnswerCallbackQuery)[-1].text


async def test_only_subscriber_enters_group(app):
    await subscribe(app, USER)
    await app.ask_to_join(USER)
    await app.ask_to_join(STRANGER)
    assert [c.user_id for c in app.telegram.of(ApproveChatJoinRequest)] == [USER]
    assert [c.user_id for c in app.telegram.of(DeclineChatJoinRequest)] == [STRANGER]


async def test_expired_user_is_removed_and_notified_once(app):
    await subscribe(app, USER)
    assert await close_expired(app.bot, app.db, CONFIG) == 0
    assert await close_expired(app.bot, app.db, CONFIG, LATER) == 1
    assert await close_expired(app.bot, app.db, CONFIG, LATER) == 0
    assert [(c.chat_id, c.user_id) for c in app.telegram.of(BanChatMember)] == [(GROUP, USER)]
    assert len(app.telegram.of(UnbanChatMember)) == 1
    assert "Подписка закончилась" in app.texts(USER)[-1]


async def test_removal_is_retried_after_network_error(app):
    await subscribe(app, USER)
    app.telegram.errors[BanChatMember, USER] = TelegramNetworkError
    assert await close_expired(app.bot, app.db, CONFIG, LATER) == 0
    app.telegram.errors.clear()
    assert await close_expired(app.bot, app.db, CONFIG, LATER) == 1


async def test_group_admin_does_not_break_the_check(app):
    await subscribe(app, ADMIN)
    await subscribe(app, USER)
    app.telegram.errors[BanChatMember, ADMIN] = TelegramBadRequest
    assert await close_expired(app.bot, app.db, CONFIG, LATER) == 2


async def test_stranger_cannot_use_admin_panel(app):
    await app.text(USER, "/admin")
    await app.press(USER, "admin:stats")
    await app.press(USER, "broadcast:send")
    assert app.telegram.calls == []


async def test_stats_and_list(app):
    await subscribe(app, USER)
    await app.press(ADMIN, "admin:stats")
    assert "Активных подписок: 1\nОплат: 1\nСумма: 990 ₽" in app.texts(ADMIN)[-1]
    await app.press(ADMIN, "admin:list")
    assert app.texts(ADMIN)[-1].startswith("User2: до ")


async def test_demo_expire_button(app):
    await subscribe(app, ADMIN)
    await app.press(ADMIN, "admin:expire")
    assert "Подписка закончилась" in app.texts(ADMIN)[-1]
    await app.press(ADMIN, "status")
    assert "Активной подписки нет" in app.texts(ADMIN)[-1]


async def test_broadcast_once_and_skips_blocked(app):
    for user_id in (ADMIN, USER, STRANGER):
        await app.text(user_id, "/start")
    app.telegram.errors[CopyMessage, STRANGER] = TelegramForbiddenError

    await app.press(ADMIN, "admin:broadcast")
    await app.text(ADMIN, "Скидка сегодня")
    assert app.telegram.of(CopyMessage) == []
    await app.press(ADMIN, "broadcast:send")
    await app.press(ADMIN, "broadcast:send")

    assert len(app.telegram.of(CopyMessage)) == 3
    assert "Доставлено: 2 из 3" in app.texts(ADMIN)
    assert sorted(await app.db.recipients()) == [ADMIN, USER]


async def test_admin_command_cancels_broadcast(app):
    await app.press(ADMIN, "admin:broadcast")
    await app.text(ADMIN, "/admin")
    assert app.texts(ADMIN)[-1] == "Админ-панель"
    await app.text(ADMIN, "обычный текст")
    await app.press(ADMIN, "broadcast:send")
    assert app.telegram.of(CopyMessage) == []
