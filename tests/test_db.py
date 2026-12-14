import asyncio

from bot.db import DAY


async def paid(db, now, days=30):
    await db.save_user(2, "Айдана")
    payment_id = await db.create_payment(2, 990, now)
    return await db.confirm_payment(payment_id, 2, days, now)


async def test_first_payment_starts_now(db):
    assert await paid(db, now=1000) == 1000 + 30 * DAY


async def test_renewal_extends_active_subscription(db):
    await paid(db, now=1000)
    assert await paid(db, now=1000 + DAY) == 1000 + 60 * DAY


async def test_renewal_after_expiry_starts_from_now(db):
    await paid(db, now=1000)
    later = 1000 + 100 * DAY
    assert await paid(db, now=later) == later + 30 * DAY


async def test_double_click_counts_once(db):
    await db.save_user(2, "Айдана")
    payment_id = await db.create_payment(2, 990, 1000)
    results = await asyncio.gather(*(db.confirm_payment(payment_id, 2, 30, 1000) for _ in range(5)))
    assert sorted(results, key=str) == [1000 + 30 * DAY, None, None, None, None]
    assert (await db.stats(1000))["income"] == 990


async def test_cannot_confirm_foreign_payment(db):
    await db.save_user(2, "Айдана")
    payment_id = await db.create_payment(2, 990, 1000)
    assert await db.confirm_payment(payment_id, 3, 30, 1000) is None
    assert (await db.stats(1000))["paid"] == 0


async def test_renewed_subscription_is_not_closed(db):
    await paid(db, now=1000)
    end = 1000 + 30 * DAY
    assert await db.due(end) == [2]
    await paid(db, now=end)
    assert await db.close_subscription(2, end) is False
    assert await db.due(end) == []
