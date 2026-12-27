from datetime import date, datetime, timedelta, timezone

from aiogram.methods import SendMessage

from bot.modules.portfolio.screener import ETFS, render, stats
from tests.test_bot_flow import env  # noqa: F401


def bars(closes):
    start = date(2025, 1, 1)
    return [(start + timedelta(days=i), c) for i, c in enumerate(closes)]


def test_stats():
    s = stats("SPY", bars([100.0] * 250 + [110.0, 121.0]))
    assert round(s.day_pct, 1) == 10.0 and round(s.week_pct, 1) == 21.0
    assert s.from_high_pct == 0 and s.above_sma200 is True
    s = stats("SLV", bars([100.0] * 200 + [60.0]))
    assert round(s.from_high_pct) == -40 and s.above_sma200 is False
    assert stats("X", bars([1.0])) is None


def test_render_sections():
    items = [
        stats("SPY", bars([100.0] * 250 + [101.0, 103.0])),          # тренд, у максимума
        stats("SLV", bars([100.0] * 250 + [70.0, 69.0])),            # −31% от максимума
        stats("XLV", bars([100.0] * 250 + [100.0, 99.0])),
        stats("IBIT", bars([100.0] * 250 + [90.0, 95.0])),
    ]
    text = render(items, mine={"XLV"})
    assert "🔍 <b>Обзор ETF</b>" in text and "4 фонда" in text
    leaders = text.split("<b>Слабее всех за день</b>")[0]
    assert "IBIT" in leaders.split("Лидеры дня</b>")[1].split("\n")[1]          # +5,6% — первый
    trend = text.split("Сильный тренд")[1].split("Сильно подешевели")[0]
    assert "SPY" in trend and "SLV" not in trend
    cheap = text.split("Сильно подешевели")[1]
    assert "SLV" in cheap and "-31,0%" in cheap and "Серебро" in cheap
    assert "Здравоохранение 💼" in text and "не совет" in text
    assert len(ETFS) == 34


async def test_etf_button_and_evening(env, monkeypatch):  # noqa: F811
    from bot.modules.portfolio.market import MarketClient, Quote

    async def fake_history(self, symbol):
        return bars([100.0] * 250 + [100.0, 102.0])

    monkeypatch.setattr(MarketClient, "history", fake_history)
    msg, cb, db, session = env
    await msg("/start")
    r = await cb("pf:etf")
    assert "34 фонда" in r.text

    st = session.ctx.state
    day = date(2026, 12, 23)

    async def fake_snapshot(user_id):
        return {s: Quote(s, 1.0, day, 0.5, 1.0, 0.0, False) for s in ("^GSPC", "^NDX", "SI=F", "BZ=F", "BTC-USD")}, None

    st["markets.snapshot"] = fake_snapshot
    await cb("m:briefing")                              # по умолчанию всё включено
    r = await cb("br:ev")                               # оставим только обзор ETF
    assert "Обзор ETF:</b> по будням в 23:30" in r.text and "Вечерние итоги биржи:</b> выключены" in r.text
    n = len(session.calls)
    await st["briefing.tick"](datetime(2026, 12, 23, 21, 31, tzinfo=timezone.utc))
    sent = [c.text for c in session.calls[n:] if isinstance(c, SendMessage)]
    assert len(sent) == 1 and sent[0].startswith("🔍 <b>Обзор ETF</b>")      # итоги выключены — только обзор
