from datetime import date

from aiogram.methods import SendMessage

from bot.modules.portfolio.alerts import describe, triggered
from bot.modules.portfolio.market import Quote
from tests.test_bot_flow import env  # noqa: F401


def q(price, day_pct, d=date(2026, 12, 24)):
    return Quote("SI=F", price, d, day_pct, 0.0, 0.0, True)


def test_triggered():
    assert triggered("below", 40, q(39.9, 0)) and not triggered("below", 40, q(40.1, 0))
    assert triggered("above", 100, q(100, 0))
    assert triggered("down", 2, q(1, -2.5)) and not triggered("down", 2, q(1, -1.9))
    assert triggered("up", 2, q(1, 2.1)) and not triggered("up", 2, q(1, None))
    assert describe("SI=F", "below", 40) == "Серебро: цена ниже 40,00 $/унция"
    assert describe("^GSPC", "down", 2) == "S&amp;P 500: падение за день от 2,00%"


async def test_alerts_flow(env, monkeypatch):  # noqa: F811
    from bot.modules.portfolio.market import MarketClient

    prices = {"SI=F": q(41.0, -1.0), "^GSPC": q(7000, -2.4)}

    async def fake_quote(self, symbol):
        return prices[symbol]

    monkeypatch.setattr(MarketClient, "quote", fake_quote)
    msg, cb, db, session = env
    check = session.ctx.state["alerts.check"]

    await msg("/start")
    r = await cb("pf:al")
    assert "Тревог пока нет" in r.text
    await cb("pf:al:new")
    from bot.modules.portfolio.alerts import INSTRUMENTS
    silver = next(n for n, i in enumerate(INSTRUMENTS) if i.symbol == "SI=F")
    spx = next(n for n, i in enumerate(INSTRUMENTS) if i.symbol == "^GSPC")
    r = await cb(f"pf:al:k:{silver}:below")
    assert "Сейчас: <b>41,00</b>" in r.text
    r = await msg("abc")
    assert "Нужно число" in r.text
    r = await msg("40")
    assert "Тревога сохранена" in r.text and "Серебро: цена ниже 40,00" in r.text
    await cb(f"pf:al:k:{spx}:down")
    await msg("2")

    def sent_since(n):
        return [c for c in session.calls[n:] if isinstance(c, SendMessage) and "Тревога</b>" in (c.text or "")]

    n = len(session.calls)
    await check()
    fired = sent_since(n)
    assert len(fired) == 1 and "S&amp;P 500: падение" in fired[0].text      # серебро ещё выше 40

    n = len(session.calls)
    await check()                                                            # тот же день — не повторяем
    assert sent_since(n) == []

    prices["SI=F"] = q(39.5, -3.0)
    n = len(session.calls)
    await check()
    fired = sent_since(n)
    assert len(fired) == 1 and "Серебро" in fired[0].text
    active = await db.fetchall("SELECT symbol FROM price_alerts WHERE active = 1")
    assert [a["symbol"] for a in active] == ["^GSPC"]                        # «ниже» сработала один раз

    prices["^GSPC"] = q(6900, -2.6, date(2026, 12, 28))                     # новый торговый день
    n = len(session.calls)
    await check()
    assert len(sent_since(n)) == 1

    rid = (await db.fetchone("SELECT id FROM price_alerts WHERE active = 1"))["id"]
    r = await cb(f"pf:al:del:{rid}")
    assert "Тревог пока нет" in r.text
