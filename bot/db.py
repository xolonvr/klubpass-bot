"""Все SQL-запросы. Время хранится как Unix-время в секундах."""

import asyncio
from contextlib import asynccontextmanager

import aiosqlite

DAY = 24 * 60 * 60

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id      INTEGER PRIMARY KEY,
    name    TEXT NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS payments (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    amount     INTEGER NOT NULL,
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'paid')),
    created_at INTEGER NOT NULL,
    paid_at    INTEGER
);
CREATE TABLE IF NOT EXISTS subscriptions (
    user_id    INTEGER PRIMARY KEY REFERENCES users(id),
    expires_at INTEGER NOT NULL,
    closed     INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_subscriptions_due ON subscriptions(closed, expires_at);
"""


class Database:
    def __init__(self, path: str):
        self._path = path
        self._lock = asyncio.Lock()
        self._conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        self._conn = await aiosqlite.connect(self._path, isolation_level=None)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA foreign_keys = ON")
        await self._conn.executescript(SCHEMA)

    async def close(self) -> None:
        if self._conn:
            await self._conn.close()

    @asynccontextmanager
    async def _transaction(self):
        """Либо выполняются все запросы внутри блока, либо ни один."""
        async with self._lock:
            await self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield self._conn
            except BaseException:
                await self._conn.execute("ROLLBACK")
                raise
            await self._conn.execute("COMMIT")

    async def _all(self, sql: str, *params) -> list[aiosqlite.Row]:
        async with self._lock:
            return list(await self._conn.execute_fetchall(sql, params))

    async def _run(self, sql: str, *params) -> int:
        async with self._lock:
            cursor = await self._conn.execute(sql, params)
            return cursor.rowcount

    # Пользователи

    async def save_user(self, user_id: int, name: str) -> None:
        await self._run(
            "INSERT INTO users (id, name) VALUES (?, ?) "
            "ON CONFLICT(id) DO UPDATE SET name = excluded.name, blocked = 0",
            user_id,
            name,
        )

    async def mark_blocked(self, user_id: int) -> None:
        await self._run("UPDATE users SET blocked = 1 WHERE id = ?", user_id)

    async def recipients(self) -> list[int]:
        return [r["id"] for r in await self._all("SELECT id FROM users WHERE blocked = 0")]

    # Платежи

    async def create_payment(self, user_id: int, amount: int, now: int) -> int:
        async with self._transaction() as conn:
            cursor = await conn.execute(
                "INSERT INTO payments (user_id, amount, created_at) VALUES (?, ?, ?)",
                (user_id, amount, now),
            )
            return cursor.lastrowid

    async def confirm_payment(
        self, payment_id: int, user_id: int, days: int, now: int
    ) -> int | None:
        """Отмечает платёж оплаченным и продлевает подписку.

        Возвращает новую дату окончания. Если платёж чужой или уже учтён,
        возвращает None: повторное нажатие не продлит подписку второй раз.
        """
        async with self._transaction() as conn:
            cursor = await conn.execute(
                "UPDATE payments SET status = 'paid', paid_at = ? "
                "WHERE id = ? AND user_id = ? AND status = 'pending'",
                (now, payment_id, user_id),
            )
            if cursor.rowcount == 0:
                return None

            rows = list(
                await conn.execute_fetchall(
                    "SELECT expires_at FROM subscriptions WHERE user_id = ?", (user_id,)
                )
            )
            # Действующая подписка продлевается с её конца, истёкшая с текущего момента.
            start = max(now, rows[0]["expires_at"]) if rows else now
            expires_at = start + days * DAY
            await conn.execute(
                "INSERT INTO subscriptions (user_id, expires_at) VALUES (?, ?) "
                "ON CONFLICT(user_id) DO UPDATE SET expires_at = excluded.expires_at, closed = 0",
                (user_id, expires_at),
            )
            return expires_at

    # Подписки

    async def active_until(self, user_id: int, now: int) -> int | None:
        rows = await self._all(
            "SELECT expires_at FROM subscriptions WHERE user_id = ? AND expires_at > ?",
            user_id,
            now,
        )
        return rows[0]["expires_at"] if rows else None

    async def due(self, now: int) -> list[int]:
        rows = await self._all(
            "SELECT user_id FROM subscriptions WHERE closed = 0 AND expires_at <= ?", now
        )
        return [r["user_id"] for r in rows]

    async def close_subscription(self, user_id: int, now: int) -> bool:
        """False, если подписку успели продлить."""
        changed = await self._run(
            "UPDATE subscriptions SET closed = 1 "
            "WHERE user_id = ? AND closed = 0 AND expires_at <= ?",
            user_id,
            now,
        )
        return changed > 0

    async def expire_now(self, user_id: int, now: int) -> bool:
        changed = await self._run(
            "UPDATE subscriptions SET expires_at = ? WHERE user_id = ? AND expires_at > ?",
            now,
            user_id,
            now,
        )
        return changed > 0

    # Админ-панель

    async def stats(self, now: int) -> aiosqlite.Row:
        rows = await self._all(
            "SELECT (SELECT COUNT(*) FROM users) AS users, "
            "(SELECT COUNT(*) FROM subscriptions WHERE expires_at > ?) AS active, "
            "(SELECT COUNT(*) FROM payments WHERE status = 'paid') AS paid, "
            "(SELECT COALESCE(SUM(amount), 0) FROM payments WHERE status = 'paid') AS income",
            now,
        )
        return rows[0]

    async def subscribers(self, now: int, limit: int = 20) -> list[aiosqlite.Row]:
        return await self._all(
            "SELECT u.name, s.expires_at FROM subscriptions s JOIN users u ON u.id = s.user_id "
            "WHERE s.expires_at > ? ORDER BY s.expires_at LIMIT ?",
            now,
            limit,
        )
