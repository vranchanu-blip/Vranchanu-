"""История портфеля и сравнение с индексами: хранение, расчёт доходности по периодам."""
from __future__ import annotations

from datetime import date, timedelta

from bot.db import Database
from bot.modules.portfolio.ibkr import Portfolio

PERIODS = {
    "1m": ("1 месяц", 31),
    "3m": ("3 месяца", 92),
    "ytd": ("с начала года", None),
    "1y": ("1 год", 366),
}


def period_start(key: str, today: date) -> date:
    days = PERIODS[key][1]
    if days is None:
        return date(today.year, 1, 1) - timedelta(days=1)  # от закрытия последнего дня прошлого года
    return today - timedelta(days=days)


async def save_history(db: Database, user_id: int, pf: Portfolio) -> None:
    """Запомнить стоимость счёта по дням из свежего отчёта (старые дни не теряются при смене года)."""
    if pf.stale or not pf.nav_history:
        return
    conn = db.conn
    assert conn
    await conn.executemany(
        "INSERT INTO portfolio_history(user_id, day, nav, flow) VALUES(?, ?, ?, ?) "
        "ON CONFLICT(user_id, day) DO UPDATE SET nav = excluded.nav, flow = excluded.flow",
        [
            (user_id, day.isoformat(), nav,
             pf.flows.get(day, 0.0) if pf.has_cash_transactions else None)
            for day, nav in pf.nav_history.items() if nav
        ],
    )
    await conn.commit()


async def load_levels(db: Database, user_id: int) -> list[tuple[date, float]]:
    """Индекс доходности портфеля (1.0 = старт), без учёта пополнений и выводов."""
    rows = await db.fetchall(
        "SELECT day, nav, flow FROM portfolio_history WHERE user_id = ? ORDER BY day", (user_id,)
    )
    return twr_levels([(date.fromisoformat(r["day"]), r["nav"], r["flow"]) for r in rows])


def twr_levels(rows: list[tuple[date, float, float | None]]) -> list[tuple[date, float]]:
    levels: list[tuple[date, float]] = []
    level, prev = 1.0, None
    for day, nav, flow in rows:
        if prev:
            level *= (nav - (flow or 0.0)) / prev
        levels.append((day, level))
        prev = nav
    return levels


def relative(levels: list[tuple[date, float]], start: date) -> list[tuple[date, float]]:
    """Изменение в % относительно уровня на дату start (или первой точки после неё)."""
    before = [v for d, v in levels if d <= start]
    inside = [(d, v) for d, v in levels if d > start]
    if not inside:
        return []
    base = before[-1] if before else inside[0][1]
    points = ([(start, 0.0)] if before else []) + [(d, (v / base - 1) * 100) for d, v in inside]
    return points
