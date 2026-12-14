"""Имитация Telegram: обновления проходят через настоящий диспетчер, запросы записываются."""

import time
from itertools import count

import pytest
from aiogram import Bot
from aiogram.client.session.base import BaseSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.methods import CopyMessage, CreateChatInviteLink, SendMessage
from aiogram.types import Chat, ChatInviteLink, Message, MessageId, Update, User

from bot.__main__ import build_dispatcher
from bot.config import Config
from bot.db import Database

ADMIN, USER, STRANGER, GROUP = 1, 2, 3, -100500
CONFIG = Config(token="42:TEST", admin_ids=frozenset({ADMIN}), group_id=GROUP)
DISPATCHER = build_dispatcher(None, CONFIG)


class FakeTelegram(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []
        self.errors = {}

    async def make_request(self, bot, method, timeout=None):  # noqa: ASYNC109
        self.calls.append(method)
        error = self.errors.get((type(method), getattr(method, "user_id", None)))
        error = error or self.errors.get((type(method), getattr(method, "chat_id", None)))
        if error:
            raise error(method=method, message="test")
        if isinstance(method, SendMessage):
            return message(method.chat_id, method.text)
        if isinstance(method, CopyMessage):
            return MessageId(message_id=1)
        if isinstance(method, CreateChatInviteLink):
            return ChatInviteLink(
                invite_link="https://t.me/+test",
                creator=user(42),
                creates_join_request=True,
                is_primary=False,
                is_revoked=False,
            )
        return True

    async def stream_content(self, *args, **kwargs):
        yield b""

    async def close(self):
        pass

    def of(self, kind):
        return [call for call in self.calls if isinstance(call, kind)]


def user(user_id):
    return User(id=user_id, is_bot=False, first_name=f"User{user_id}")


def message(chat_id, text):
    return Message(
        message_id=10,
        date=int(time.time()),
        chat={"id": chat_id, "type": "private"},
        from_user=user(chat_id),
        text=text,
    )


class App:
    def __init__(self, db):
        self.db = db
        self.telegram = FakeTelegram()
        self.bot = Bot(CONFIG.token, session=self.telegram)
        self._ids = count(1)

    async def _feed(self, **event):
        await DISPATCHER.feed_update(self.bot, Update(update_id=next(self._ids), **event))

    async def text(self, user_id, text):
        await self._feed(message=message(user_id, text))

    async def group_text(self, user_id, text):
        event = message(user_id, text).model_copy(
            update={"chat": Chat(id=GROUP, type="supergroup", title="Группа")}
        )
        await self._feed(message=event)

    async def press(self, user_id, data):
        await self._feed(
            callback_query={
                "id": "1",
                "from": user(user_id),
                "chat_instance": "1",
                "data": data,
                "message": message(user_id, "кнопка"),
            }
        )

    async def ask_to_join(self, user_id):
        await self._feed(
            chat_join_request={
                "chat": {"id": GROUP, "type": "supergroup", "title": "Группа"},
                "from": user(user_id),
                "user_chat_id": user_id,
                "date": int(time.time()),
            }
        )

    def texts(self, user_id):
        return [call.text for call in self.telegram.of(SendMessage) if call.chat_id == user_id]


@pytest.fixture
async def db(tmp_path):
    database = Database(str(tmp_path / "test.db"))
    await database.connect()
    yield database
    await database.close()


@pytest.fixture
def app(db):
    DISPATCHER["db"] = db
    DISPATCHER.fsm.storage = MemoryStorage()
    return App(db)
