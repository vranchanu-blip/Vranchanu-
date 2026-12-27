"""Точка входа: python -m bot"""
from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import sys
import time
import traceback
from typing import Any, Awaitable, Callable

import httpx
from aiogram import BaseMiddleware, Bot, Dispatcher
from dotenv import load_dotenv
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.types import BotCommand, TelegramObject, User

from bot.config import load_settings
from bot.core.menu import setup_core
from bot.core.registry import AppContext
from bot.db import Database
from bot.modules import briefing, portfolio, tasks, weather

log = logging.getLogger(__name__)

# Порядок = порядок кнопок в главном меню.
MODULES = [weather, portfolio, tasks, briefing]  # briefing — последним: берёт данные у остальных


class UserMiddleware(BaseMiddleware):
    """Регистрирует/обновляет пользователя в БД при каждом апдейте."""

    def __init__(self, db: Database):
        self.db = db

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user: User | None = data.get("event_from_user")
        if user and not user.is_bot:
            await self.db.upsert_user(user.id, user.username, user.first_name)
        return await handler(event, data)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = load_settings()
    db = Database(settings.db_path)
    await db.connect()
    bot = Bot(settings.bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    ctx = AppContext(settings=settings, db=db, bot=bot)

    loaded = [m.setup(ctx) for m in MODULES]
    dp = Dispatcher()
    dp.update.outer_middleware(UserMiddleware(db))
    dp.include_router(setup_core(ctx, loaded))
    for module in loaded:
        dp.include_router(module.router)

    await bot.set_my_commands([
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="weather", description="Погода"),
        BotCommand(command="market", description="Рынки: индексы, серебро, нефть, биткоин"),
        BotCommand(command="ibkr", description="Мой портфель Interactive Brokers"),
        BotCommand(command="chart", description="График: портфель против индексов"),
        BotCommand(command="alerts", description="Ценовые тревоги"),
        BotCommand(command="fx", description="Курсы валют"),
        BotCommand(command="etf", description="Обзор ETF: лидеры, тренды, подешевевшие"),
        BotCommand(command="briefing", description="Утренний брифинг и вечерние итоги"),
        BotCommand(command="todo", description="Дела: напоминания и списки"),
        BotCommand(command="remind", description="Напоминание: /remind завтра в 9 позвонить"),
        BotCommand(command="help", description="Помощь"),
    ])

    ver = version()
    if await db.get_kv("running_version") != ver:
        await db.set_kv("running_version", ver)
        for admin in settings.admin_ids:
            try:
                await bot.send_message(admin, f"✅ Бот запущен. Версия: {ver}")
            except Exception:  # noqa: BLE001
                log.warning("startup notice to %s failed", admin)

    tasks = [asyncio.create_task(job()) for job in ctx.background]
    try:
        await dp.start_polling(bot)
    finally:
        for t in tasks:
            t.cancel()
        for close in ctx.shutdown:
            await close()
        await db.close()
        await bot.session.close()


def version() -> str:
    try:
        out = subprocess.run(["git", "-C", os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                              "log", "-1", "--format=%h %cd", "--date=format:%d.%m %H:%M"],
                             capture_output=True, text=True, timeout=10)
        return out.stdout.strip() or "?"
    except Exception:  # noqa: BLE001
        return "?"


def notify_admins(text: str) -> None:
    """Сообщение админам напрямую через Telegram API — работает, даже если бот не запустился."""
    load_dotenv()
    token = os.getenv("BOT_TOKEN", "").strip()
    admins = [a.strip() for a in os.getenv("ADMIN_IDS", "").split(",") if a.strip()]
    for admin in admins:
        try:
            httpx.post(f"https://api.telegram.org/bot{token}/sendMessage",
                       data={"chat_id": admin, "text": text[:4000]}, timeout=15)
        except Exception:  # noqa: BLE001
            pass


def report_crash() -> None:
    """Текст ошибки — в журнал и админам в Telegram (не чаще раза в 10 минут)."""
    tb = traceback.format_exc()
    print(tb, file=sys.stderr, flush=True)
    load_dotenv()
    marker = os.path.join(os.path.dirname(os.getenv("DB_PATH", "data/bot.db")) or ".", ".last_crash_report")
    try:
        if os.path.exists(marker) and time.time() - os.path.getmtime(marker) < 600:
            return
        os.makedirs(os.path.dirname(marker) or ".", exist_ok=True)
        with open(marker, "w") as f:
            f.write(tb)
    except OSError:
        pass
    notify_admins(f"⚠️ Бот упал при работе (версия {version()}):\n\n{tb[-3000:]}")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except SystemExit as exc:
        if exc.code not in (None, 0):
            print(exc.code, file=sys.stderr, flush=True)
    except KeyboardInterrupt:
        pass
    except BaseException:  # noqa: BLE001
        report_crash()
    finally:
        # Процесс должен завершиться в любом случае — systemd перезапустит его
        # и при перезапуске подтянет свежий код.
        logging.shutdown()
        os._exit(1)
