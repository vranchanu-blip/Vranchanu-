import sqlite3

from bot.db import Database


async def test_upgrade_drops_old_parts_tables(tmp_path):
    """База со старой схемой (как на сервере) должна открываться новой версией без ошибок."""
    path = tmp_path / "bot.db"
    con = sqlite3.connect(path)
    con.execute("PRAGMA journal_mode = WAL")
    con.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT, first_name TEXT, created_at TEXT NOT NULL);
        INSERT INTO users VALUES (1, 'u', 'U', '2026-01-01');
        CREATE TABLE parts_settings (user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                                     client_id TEXT, client_secret TEXT);
        INSERT INTO parts_settings VALUES (1, 'app', 'secret');
        CREATE TABLE parts_seen (user_id INTEGER, item_id TEXT, seen_at TEXT, PRIMARY KEY (user_id, item_id));
    """)
    con.commit()
    con.close()

    for _ in range(2):  # и повторный запуск тоже
        db = Database(str(path))
        await db.connect()
        tables = {r["name"] for r in await db.fetchall("SELECT name FROM sqlite_master WHERE type='table'")}
        assert "parts_settings" not in tables and "parts_seen" not in tables
        assert {"users", "places", "reminders", "ibkr_accounts"} <= tables
        assert (await db.fetchone("SELECT id FROM users"))["id"] == 1
        await db.close()


async def test_failed_connect_closes_connection(tmp_path, monkeypatch):
    import pytest
    import bot.db as dbmod
    monkeypatch.setattr(dbmod, "SCHEMA", "THIS IS NOT SQL;")
    db = Database(str(tmp_path / "x.db"))
    with pytest.raises(Exception):
        await db.connect()
    assert db.conn is None
