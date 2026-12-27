"""Прогон экранов бота через Dispatcher с поддельной сессией Telegram (без сети)."""
from datetime import datetime

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.enums import ParseMode
from aiogram.methods import AnswerCallbackQuery, DeleteMessage, EditMessageText, SendMessage, SendPhoto
from aiogram.types import CallbackQuery, Chat, Location, Message, Update, User

from bot.__main__ import MODULES, UserMiddleware
from bot.config import Settings
from bot.core.menu import setup_core
from bot.core.registry import AppContext
from bot.db import Database


class FakeSession(BaseSession):
    def __init__(self):
        super().__init__()
        self.calls = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        if isinstance(method, (SendMessage, EditMessageText)):
            return Message(message_id=len(self.calls), date=datetime.now(),
                           chat=Chat(id=1, type="private"), text=method.text).as_(bot)
        if isinstance(method, SendPhoto):
            return Message(message_id=len(self.calls), date=datetime.now(),
                           chat=Chat(id=1, type="private"), caption=method.caption).as_(bot)
        if isinstance(method, (AnswerCallbackQuery, DeleteMessage)):
            return True
        raise AssertionError(f"unexpected {method!r}")

    async def stream_content(self, *a, **k):  # pragma: no cover
        raise NotImplementedError

    async def close(self):
        pass


USER = User(id=1, is_bot=False, first_name="Test")
CHAT = Chat(id=1, type="private")


@pytest.fixture
async def env():
    db = Database(":memory:")
    await db.connect()
    session = FakeSession()
    bot = Bot("42:TEST", session=session, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    settings = Settings(bot_token="42:TEST", admin_ids=frozenset({1}), db_path=":memory:")
    ctx = AppContext(settings=settings, db=db, bot=bot)
    loaded = [m.setup(ctx) for m in MODULES]
    dp = Dispatcher()
    dp.update.outer_middleware(UserMiddleware(db))
    dp.include_router(setup_core(ctx, loaded))
    for m in loaded:
        dp.include_router(m.router)
    counter = {"n": 0}

    async def msg(text=None, location=None):
        counter["n"] += 1
        upd = Update(update_id=counter["n"], message=Message(
            message_id=counter["n"], date=datetime.now(), chat=CHAT, from_user=USER, text=text,
            location=location, entities=None))
        await dp.feed_update(bot, upd)
        return session.calls[-1]

    async def cb(data):
        counter["n"] += 1
        m = Message(message_id=1, date=datetime.now(), chat=CHAT, from_user=USER, text="x")
        upd = Update(update_id=counter["n"], callback_query=CallbackQuery(
            id=str(counter["n"]), from_user=USER, chat_instance="c", message=m, data=data))
        await dp.feed_update(bot, upd)
        return [c for c in session.calls if isinstance(c, (EditMessageText, SendMessage))][-1]

    session.ctx = ctx
    yield msg, cb, db, session
    for close in ctx.shutdown:
        await close()
    await db.close()


FORECAST = {
    "current": {"time": "2026-11-25T11:45", "temperature_2m": 5.4, "apparent_temperature": 2.1,
                "relative_humidity_2m": 81, "weather_code": 3, "wind_speed_10m": 4.2,
                "wind_direction_10m": 315, "is_day": 1},
    "hourly": {"time": [f"2026-11-25T{h:02d}:00" for h in range(24)],
               "temperature_2m": [float(h % 9) for h in range(24)],
               "weather_code": [61] * 24, "precipitation_probability": [50] * 24},
    "daily": {"time": ["2026-11-25", "2026-11-26", "2026-11-27", "2026-11-28"],
              "weather_code": [3, 61, 0, 71], "temperature_2m_max": [7, 6, 4, 1],
              "temperature_2m_min": [1, 2, -3, -5], "precipitation_probability_max": [20, 70, 0, 40],
              "sunrise": ["2026-11-25T07:31"] * 4, "sunset": ["2026-11-25T16:45"] * 4},
}


def test_render_forecast():
    from bot.modules.weather.api import Forecast
    text = Forecast(FORECAST).render("Кишинёв, Молдова")
    assert "Кишинёв, Молдова" in text and "<b>+5°</b>  пасмурно" in text
    assert "Ощущается как +2°" in text and "4 м/с, СЗ" in text
    assert "<code>12:00</code>" in text and "<code>21:00</code>" in text
    assert "Чт 26.11" in text and "-5°…+1°" in text and "☔ 70%" in text
    assert "🌅 07:31" in text


async def test_full_flow(env, monkeypatch):
    from bot.modules.weather.api import Forecast, WeatherClient

    async def fake_forecast(self, lat, lon, fresh=False):
        return Forecast({**FORECAST, "timezone": "Europe/Bucharest"})

    async def fake_place(self, lat, lon):
        return "Отопень, Румыния"

    monkeypatch.setattr(WeatherClient, "forecast", fake_forecast)
    monkeypatch.setattr(WeatherClient, "place_name", fake_place)

    msg, cb, db, session = env
    r = await msg("/start")
    assert "Test!" in r.text and "Чем займёмся" in r.text
    titles = [b.text for row in r.reply_markup.inline_keyboard for b in row]
    assert titles[:4] == ["🌤 Погода", "📈 Рынки", "📝 Дела", "☀️ Сводки"] and "🔧 Запчасти" not in titles

    # первое место
    r = await cb("m:weather")
    assert "Добавим место" in r.text and r.reply_markup.keyboard[0][0].request_location
    r = await msg(location=Location(latitude=44.55, longitude=26.07))
    assert "Как назвать" in r.text
    pid = (await db.fetchone("SELECT id FROM places"))["id"]
    r = await cb(f"wx:nm:{pid}:home")
    assert "🏠 Дом" in r.text and "Прогноз" in r.text
    assert (await db.fetchone("SELECT tz FROM places"))["tz"] == "Europe/Bucharest"

    # второе место со своим названием
    r = await cb("wx:places")
    assert "✅ 🏠 Дом" in [b.text for row in r.reply_markup.inline_keyboard for b in row]
    r = await cb("wx:add")
    assert "Добавим место" in r.text
    r = await msg(location=Location(latitude=47.0, longitude=28.8))
    r = await msg("Мама")
    assert "<b>Мама</b>" in r.text
    buttons = [b.text for row in r.reply_markup.inline_keyboard for b in row]
    assert "• Мама" in buttons and "🏠 Дом" in buttons
    r = await cb(f"wx:pl:{pid}")
    assert "🏠 Дом" in r.text.splitlines()[0]

    # уведомления
    r = await cb("wx:notif")
    assert "выключен" in r.text and "🏠 Дом" in r.text
    r = await cb("wx:morning")
    assert "Во сколько" in r.text
    r = await cb("wx:mt:0730")
    assert "каждый день в 07:30" in r.text
    r = await cb("wx:mt:custom")
    r = await msg("25:00")
    assert "Не понял" in r.text
    r = await msg("6.45")
    assert "каждый день в 06:45" in r.text
    r = await cb("wx:alerts")
    assert "⚠️ Предупреждения: вкл" in [b.text for row in r.reply_markup.inline_keyboard for b in row]

    # удаление
    r = await cb("wx:delmode")
    r = await cb(f"wx:del:{pid}")
    assert "Дом" not in r.text and len(await db.fetchall("SELECT * FROM places")) == 1

    r = await msg("❌ Отмена")
    assert "Главное меню" in r.text
    r = await cb("core:help")
    assert "Погода" in r.text
    r = await msg("/admin")
    assert "Пользователей: 1" in r.text
    from bot.modules.portfolio.market import MarketClient

    async def fake_quote(self, symbol):
        raise RuntimeError("offline")

    monkeypatch.setattr(MarketClient, "quote", fake_quote)
    r = await cb("m:portfolio")
    assert "S&amp;P 500</b> — нет данных" in r.text and "Биткоин</b> — нет данных" in r.text

    from bot.modules.portfolio.ibkr import IbkrClient, IbkrError, parse_statement
    from tests.test_ibkr import STATEMENT

    async def fake_portfolio(self, token, query_id, fresh=False):
        assert token == "1234567890abcdef" and query_id == "987654"
        return parse_statement(STATEMENT)

    monkeypatch.setattr(IbkrClient, "portfolio", fake_portfolio)
    r = await cb("pf:ibkr")
    assert "Flex Query" in r.text
    r = await cb("pf:ibkr:setup")
    r = await msg("short")
    assert "Не похоже" in r.text
    r = await msg("1234567890abcdef")
    assert "Query ID" in r.text and any(isinstance(c, DeleteMessage) for c in session.calls)
    r = await msg("abc")
    assert "число" in r.text
    r = await msg("987654")
    assert "IBKR подключён" in r.text and "AAPL" in r.text
    r = await cb("pf:ibkr")
    assert "Портфель IBKR" in r.text

    # IBKR перестал отвечать — показываем последний сохранённый отчёт
    async def broken(self, token, query_id, fresh=False):
        raise IbkrError("Нет связи с IBKR (ConnectError).")

    await db.set_kv("ibkr_last:1", STATEMENT)
    monkeypatch.setattr(IbkrClient, "portfolio", broken)
    r = await cb("pf:ibkr:refresh")
    assert "показан последний полученный отчёт" in r.text and "AAPL" in r.text
    assert "Причина: Нет связи с IBKR (ConnectError)." in r.text
    r = await cb("pf:ibkr:offok")
    assert "Flex Query" in r.text and await db.fetchone("SELECT * FROM ibkr_accounts") is None
    assert await db.get_kv("ibkr_last:1") is None
    r = await cb("core:main")
    assert "Чем займёмся" in r.text
