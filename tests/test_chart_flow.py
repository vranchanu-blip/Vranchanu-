from datetime import date, timedelta

from aiogram.methods import SendPhoto

from tests.test_bot_flow import env  # noqa: F401
from tests.test_ibkr import YTD_STATEMENT


async def test_chart_button(env, monkeypatch):  # noqa: F811
    from bot.modules.portfolio.ibkr import IbkrClient, parse_statement
    from bot.modules.portfolio.market import MarketClient

    today = date.today()
    bars = [(today - timedelta(days=200 - i), 100.0 + i) for i in range(200)]

    async def fake_history(self, symbol):
        return bars

    async def fake_portfolio(self, token, query_id, fresh=False):
        pf = parse_statement(YTD_STATEMENT)
        pf.raw = YTD_STATEMENT
        return pf

    monkeypatch.setattr(MarketClient, "history", fake_history)
    monkeypatch.setattr(IbkrClient, "portfolio", fake_portfolio)

    msg, cb, db, session = env
    await msg("/start")
    await db.execute("INSERT INTO ibkr_accounts VALUES(1, 'tok', '1', 'x')")

    before = len(session.calls)
    await cb("pf:chart:1y")
    photos = [c for c in session.calls[before:] if isinstance(c, SendPhoto)]
    assert len(photos) == 1
    cap = photos[0].caption
    assert "Доходность — 1 год" in cap and "S&amp;P 500" in cap and "Nasdaq-100" in cap
    assert "Мой портфель" in cap and "история портфеля в боте — с 21.11.2026" in cap
    # история портфеля сохранилась в базе для следующих графиков
    rows = await db.fetchall("SELECT day, nav, flow FROM portfolio_history ORDER BY day")
    assert [r["day"] for r in rows] == ["2026-11-21", "2026-11-24"] and rows[1]["flow"] == 105.0
