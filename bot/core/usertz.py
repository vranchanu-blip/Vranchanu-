"""Часовой пояс пользователя: по активному месту из «Погоды», иначе Бухарест."""
from __future__ import annotations

from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from bot.db import Database

DEFAULT_TZ = "Europe/Bucharest"


async def user_zone(db: Database, user_id: int) -> ZoneInfo:
    row = await db.fetchone(
        "SELECT p.tz FROM users u JOIN places p ON p.id = u.active_place_id WHERE u.id = ?", (user_id,)
    )
    try:
        return ZoneInfo((row["tz"] if row else None) or DEFAULT_TZ)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo(DEFAULT_TZ)
