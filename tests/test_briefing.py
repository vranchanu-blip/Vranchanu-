from datetime import date, datetime, timezone

from aiogram.methods import SendMessage

from bot.modules.portfolio.market import Quote
from tests.test_bot_flow import env  # noqa: F401
from tests.test_fx import XML


def quotes(day):
    return {s: Quote(s, 100.0, day, -1.5, 4.0, 0.0, False) for s in ("^GSPC", "^NDX", "SI=F", "BZ=F", "BTC-USD")}


async def test_briefing(env, monkeypatch):  # noqa: F811
    from bot.modules.portfolio.fx import parse_fx

    msg, cb, db, session = env
    st = session.ctx.state
    market_day = {"d": date(2026, 12, 23)}

    async def fake_snapshot(user_id):
        return quotes(market_day["d"]), None

    async def fake_weather(user_id):
        return "☁️ Отопень: <b>+3°</b>, пасмурно"

    async def fake_fx():
        return parse_fx(XML)

    st["markets.snapshot"] = fake_snapshot
    st["weather.short"] = fake_weather
    st["fx.latest"] = fake_fx
    tick = st["briefing.tick"]

    await msg("/start")
    r = await cb("m:briefing")                          # по умолчанию всё включено
    assert "каждый день в 07:30" in r.text and "Вечерние итоги биржи:</b> по будням в 23:30" in r.text
    r = await cb("br:etf")                              # обзор ETF в этом тесте не нужен
    assert "Обзор ETF:</b> выключен" in r.text
    await db.execute(
        "INSERT INTO reminders(user_id, text, due_at, tz, created_at) VALUES(1, 'Позвонить в банк', "
        "'2026-12-23T08:00:00+00:00', 'Europe/Bucharest', 'x')")

    def sent(n):
        return [c.text for c in session.calls[n:] if isinstance(c, SendMessage)]

    n = len(session.calls)
    await tick(datetime(2026, 12, 23, 5, 0, tzinfo=timezone.utc))      # 07:00 в Бухаресте — рано
    assert sent(n) == []
    await tick(datetime(2026, 12, 23, 5, 31, tzinfo=timezone.utc))     # 07:31
    texts = sent(n)
    assert len(texts) == 1 and texts[0].startswith("☀️ <b>Доброе утро!</b> Среда, 23.12")
    assert "Отопень" in texts[0] and "S&amp;P 500: 🔴 <b>-1,50%</b> · с н.г. 🟢 <b>+4,00%</b>" in texts[0]
    assert "1 EUR = <b>5,0910</b> lei" in texts[0] and "• 10:00 — Позвонить в банк" in texts[0]
    n = len(session.calls)
    await tick(datetime(2026, 12, 23, 5, 40, tzinfo=timezone.utc))     # уже было
    assert sent(n) == []

    # вечер: 16:30 Нью-Йорк = 21:30 UTC
    await tick(datetime(2026, 12, 23, 21, 31, tzinfo=timezone.utc))
    texts = sent(n)
    assert len(texts) == 1 and "Итоги дня на бирже США</b> · 23.12" in texts[0]

    # праздник: котировки не за сегодня — сводку не шлём
    n = len(session.calls)
    await tick(datetime(2026, 12, 24, 21, 31, tzinfo=timezone.utc))
    assert not [t for t in sent(n) if "Итоги" in t]

    # выходной
    market_day["d"] = date(2026, 12, 26)
    n = len(session.calls)
    await tick(datetime(2026, 12, 26, 21, 31, tzinfo=timezone.utc))
    assert not [t for t in sent(n) if "Итоги" in t]



async def test_enable_defaults_for_existing_users(env):  # noqa: F811
    msg, cb, db, session = env
    await msg("/start")
    await db.execute("INSERT INTO briefing(user_id) VALUES(1)")          # старая запись: всё выключено
    await session.ctx.state["briefing.enable_defaults"]()
    row = await db.fetchone("SELECT morning_time, evening, etf FROM briefing WHERE user_id = 1")
    assert (row["morning_time"], row["evening"], row["etf"]) == ("07:30", 1, 1)
    await cb("br:t:off")                                                 # выключили сами — больше не включаем
    await session.ctx.state["briefing.enable_defaults"]()
    assert (await db.fetchone("SELECT morning_time FROM briefing WHERE user_id = 1"))["morning_time"] is None
