"""Настройки из переменных окружения или файла .env."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv


@dataclass(frozen=True)
class Config:
    token: str
    admin_ids: frozenset[int]
    group_id: int | None = None
    price: int = 990
    days: int = 30
    db_path: str = "bot.db"


def load_config() -> Config:
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit("Впиши BOT_TOKEN в файл .env")

    admins = os.getenv("ADMIN_IDS", "")
    group = os.getenv("GROUP_ID", "").strip()
    return Config(
        token=token,
        admin_ids=frozenset(int(x) for x in admins.split(",") if x.strip()),
        group_id=int(group) if group else None,
        price=int(os.getenv("PRICE") or 990),
        days=int(os.getenv("SUBSCRIPTION_DAYS") or 30),
        db_path=os.getenv("DB_PATH") or "bot.db",
    )
