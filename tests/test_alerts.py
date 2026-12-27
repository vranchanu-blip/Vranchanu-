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


async def test_preset_and_portfolio_alert(env, monkeypatch):  # noqa: F811
    from bot.modules.portfolio.alerts import PRESET
    from bot.modules.portfolio.ibkr import IbkrClient, parse_statement
    from bot.modules.portfolio.market import MarketClient
    from tests.test_ibkr import YTD_STATEMENT

    async def fake_quote(self, symbol):
        return q(100.0, 0.1)

    async def fake_portfolio(self, token, query_id, fresh=False):
        return parse_statement(YTD_STATEMENT)          # доходность за 24.11: −2,61%

    monkeypatch.setattr(MarketClient, "quote", fake_quote)
    monkeypatch.setattr(IbkrClient, "portfolio", fake_portfolio)
    msg, cb, db, session = env
    check = session.ctx.state["alerts.check"]
    await msg("/start")
    await db.execute("INSERT INTO ibkr_accounts VALUES(1, 'tok', '1', 'x')")

    r = await cb("pf:al:preset")
    assert f"Добавлено тревог: {len(PRESET) + 2}" in r.text and "💼 Мой портфель: падение за день от 2,00%" in r.text
    assert "S&amp;P 500: падение за день от 2,00%" in r.text and "Биткоин: рост за день от 6,00%" in r.text
    assert "📊 Каждая позиция портфеля: рост или падение за день от 2,00%" in r.text
    r = await cb("pf:al:preset")
    assert "Набор уже включён" in r.text

    r = await cb("pf:al:new")
    assert "💼 Мой портфель" in [b.text for row in r.reply_markup.inline_keyboard for b in row]

    def fired(n):
        return [c.text for c in session.calls[n:] if isinstance(c, SendMessage) and "Тревога</b>" in (c.text or "")]

    n = len(session.calls)
    await check(now=0.0)
    texts = fired(n)
    assert len(texts) == 1 and "Мой портфель" in texts[0] and "Доходность за 24.11: <b>-2,61%</b>" in texts[0]
    assert not any("позиции портфеля" in t for t in texts)                 # все бумаги сегодня +0,1%
    n = len(session.calls)
    await check(now=4000.0)                                   # через час — тот же отчёт, не повторяем
    assert fired(n) == []



async def test_positions_alert(env, monkeypatch):  # noqa: F811
    from bot.modules.portfolio.alerts import yahoo_symbol
    from bot.modules.portfolio.ibkr import IbkrClient, parse_statement
    from bot.modules.portfolio.market import MarketClient
    from tests.test_ibkr import STATEMENT

    asked = []
    moves = {"AAPL": 3.1, "VWCE.DE": -0.5}

    async def fake_quote(self, symbol):
        asked.append(symbol)
        return Quote(symbol, 100.0, date(2026, 12, 24), moves.get(symbol, 0.0), 0.0, 0.0, True)

    async def fake_portfolio(self, token, query_id, fresh=False):
        return parse_statement(STATEMENT)               # позиции AAPL (USD) и VWCE (EUR)

    monkeypatch.setattr(MarketClient, "quote", fake_quote)
    monkeypatch.setattr(IbkrClient, "portfolio", fake_portfolio)
    msg, cb, db, session = env
    check = session.ctx.state["alerts.check"]
    await msg("/start")
    await db.execute("INSERT INTO ibkr_accounts VALUES(1, 'tok', '1', 'x')")
    await cb("pf:al:k:p:move")
    r = await msg("2")
    assert "📊 Каждая позиция портфеля" in r.text

    def fired(n):
        return [c.text for c in session.calls[n:] if isinstance(c, SendMessage) and "позиции портфеля" in (c.text or "")]

    n = len(session.calls)
    await check(now=0.0)
    texts = fired(n)
    assert len(texts) == 1 and "AAPL" in texts[0] and "+3,10%" in texts[0] and "VWCE" not in texts[0]
    assert set(asked) >= {"AAPL", "VWCE.DE"}
    n = len(session.calls)
    await check(now=10.0)                                  # тот же день — AAPL не повторяем
    assert fired(n) == []
    moves["VWCE.DE"] = -2.4
    n = len(session.calls)
    await check(now=20.0)
    texts = fired(n)
    assert len(texts) == 1 and "VWCE" in texts[0] and "AAPL" not in texts[0]
    assert yahoo_symbol("ABBN", "CHF") == "ABBN.SW" and yahoo_symbol("QQQM", "USD") == "QQQM"
