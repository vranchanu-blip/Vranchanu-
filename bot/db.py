"""Тонкая обёртка над SQLite. Каждый модуль экосистемы добавляет свои таблицы в SCHEMA."""
from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Any, Iterable

import aiosqlite

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id          INTEGER PRIMARY KEY,           -- Telegram user id
    username    TEXT,
    first_name  TEXT,
    created_at  TEXT NOT NULL
);

-- ===== Модуль «Погода» =====
CREATE TABLE IF NOT EXISTS places (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name        TEXT NOT NULL,
    lat         REAL NOT NULL,
    lon         REAL NOT NULL,
    tz          TEXT,                            -- часовой пояс места (из прогноза)
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_places_user ON places(user_id);

-- ===== Модуль «Портфель» =====
CREATE TABLE IF NOT EXISTS ibkr_accounts (
    user_id     INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    token       TEXT NOT NULL,                   -- токен Flex Web Service (только чтение отчётов)
    query_id    TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

-- История стоимости портфеля по дням (из отчётов IBKR) — для графиков
CREATE TABLE IF NOT EXISTS portfolio_history (
    user_id  INTEGER NOT NULL,
    day      TEXT NOT NULL,                      -- ISO дата отчёта
    nav      REAL NOT NULL,                      -- стоимость счёта в базовой валюте
    flow     REAL,                               -- пополнения(+)/выводы(−) за день; NULL — неизвестно
    PRIMARY KEY (user_id, day)
);

-- Ценовые тревоги
CREATE TABLE IF NOT EXISTS price_alerts (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    symbol      TEXT NOT NULL,
    kind        TEXT NOT NULL,                   -- above | below | up | down
    value       REAL NOT NULL,
    active      INTEGER NOT NULL DEFAULT 1,
    last_fired  TEXT,                            -- дата торгов, когда сработала (для up/down)
    created_at  TEXT NOT NULL
);

-- ===== Модуль «Сводки» =====
CREATE TABLE IF NOT EXISTS briefing (
    user_id       INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    morning_time  TEXT,                          -- 'HH:MM' или NULL = выкл
    morning_sent  TEXT,                          -- дата последнего брифинга
    evening       INTEGER NOT NULL DEFAULT 0,    -- вечерние итоги биржи
    evening_sent  TEXT                           -- дата торгов последней сводки
);

-- ===== Модуль «Дела» =====
CREATE TABLE IF NOT EXISTS reminders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    due_at      TEXT NOT NULL,                   -- UTC ISO
    tz          TEXT NOT NULL,
    repeat      TEXT,                            -- daily | weekdays | weekly:N | monthly:N
    active      INTEGER NOT NULL DEFAULT 1,
    created_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reminders_due ON reminders(active, due_at);

CREATE TABLE IF NOT EXISTS todo_lists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title       TEXT NOT NULL,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS todo_items (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    list_id     INTEGER NOT NULL REFERENCES todo_lists(id) ON DELETE CASCADE,
    text        TEXT NOT NULL,
    done        INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
    key   TEXT PRIMARY KEY,
    value TEXT
);
"""

# Таблицы удалённых модулей: стираем при запуске («Запчасти» хранили ключи eBay).
DROPPED_TABLES = ["parts_seen", "parts_settings"]

# Колонки, добавленные позже: (таблица, колонка, тип). Добавляются, если их ещё нет.
MIGRATIONS = [
    ("users", "lat", "REAL"),
    ("users", "lon", "REAL"),
    ("users", "place", "TEXT"),
    ("users", "active_place_id", "INTEGER"),
    ("users", "morning_time", "TEXT"),          # 'HH:MM' или NULL = выкл
    ("users", "morning_sent", "TEXT"),          # дата последнего утреннего прогноза
    ("users", "alerts", "INTEGER NOT NULL DEFAULT 0"),
    ("briefing", "etf", "INTEGER NOT NULL DEFAULT 0"),   # ежедневный обзор ETF вечером
]


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


class Database:
    def __init__(self, path: str):
        self.path = path
        self.conn: aiosqlite.Connection | None = None

    async def connect(self) -> None:
        if self.path != ":memory:":
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
        self.conn = await aiosqlite.connect(self.path)
        self.conn.row_factory = aiosqlite.Row
        try:
            await self._prepare()
        except BaseException:
            # Иначе поток aiosqlite не даст процессу завершиться, и служба не перезапустится.
            await self.conn.close()
            self.conn = None
            raise

    async def _prepare(self) -> None:
        assert self.conn
        # Результаты PRAGMA дочитываем: незакрытый запрос держит блокировку и ломает DROP TABLE.
        for pragma in ("PRAGMA foreign_keys = ON", "PRAGMA journal_mode = WAL"):
            async with self.conn.execute(pragma) as cur:
                await cur.fetchall()
        await self.conn.executescript(SCHEMA)
        for table in DROPPED_TABLES:
            await self.conn.execute(f"DROP TABLE IF EXISTS {table}")
        for table, column, kind in MIGRATIONS:
            async with self.conn.execute(f"PRAGMA table_info({table})") as cur:
                existing = {row[1] for row in await cur.fetchall()}
            if column not in existing:
                await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {kind}")
        await self.conn.commit()

    async def close(self) -> None:
        if self.conn:
            await self.conn.close()

    async def execute(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Cursor:
        """Выполнить запрос и закоммитить. Возвращает курсор (rowcount, lastrowid)."""
        assert self.conn
        cur = await self.conn.execute(sql, tuple(params))
        await self.conn.commit()
        return cur

    async def fetchall(self, sql: str, params: Iterable[Any] = ()) -> list[aiosqlite.Row]:
        assert self.conn
        async with self.conn.execute(sql, tuple(params)) as cur:
            return list(await cur.fetchall())

    async def fetchone(self, sql: str, params: Iterable[Any] = ()) -> aiosqlite.Row | None:
        assert self.conn
        async with self.conn.execute(sql, tuple(params)) as cur:
            return await cur.fetchone()

    async def get_kv(self, key: str) -> str | None:
        row = await self.fetchone("SELECT value FROM kv WHERE key = ?", (key,))
        return row["value"] if row else None

    async def set_kv(self, key: str, value: str) -> None:
        await self.execute(
            "INSERT INTO kv(key, value) VALUES(?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (key, value),
        )

    async def upsert_user(self, user_id: int, username: str | None, first_name: str | None) -> None:
        await self.execute(
            "INSERT INTO users(id, username, first_name, created_at) VALUES(?, ?, ?, ?) "
            "ON CONFLICT(id) DO UPDATE SET username = excluded.username, "
            "first_name = excluded.first_name",
            (user_id, username, first_name, utcnow()),
        )
