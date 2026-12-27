from datetime import date, timedelta

from bot.modules.portfolio.chart import render
from bot.modules.portfolio.history import period_start, relative, twr_levels


def test_twr_ignores_deposits():
    rows = [(date(2026, 1, 2), 1000.0, 0.0), (date(2026, 1, 5), 2100.0, 1000.0), (date(2026, 1, 6), 2205.0, 0.0)]
    levels = twr_levels(rows)
    assert [round(v, 4) for _, v in levels] == [1.0, 1.1, 1.155]


def test_relative_and_period():
    today = date(2026, 12, 27)
    assert period_start("ytd", today) == date(2025, 12, 31)
    levels = [(date(2025, 12, 31), 100.0), (date(2026, 6, 1), 110.0), (date(2026, 12, 24), 120.0)]
    pts = relative(levels, period_start("ytd", today))
    assert pts[0] == (date(2025, 12, 31), 0.0) and round(pts[-1][1], 2) == 20.0
    # история начинается позже начала периода — базой берётся первая точка
    pts = relative(levels[1:], date(2026, 1, 1))
    assert pts[0][1] == 0.0 and round(pts[-1][1], 2) == round((120 / 110 - 1) * 100, 2)


def test_render_png():
    start = date(2026, 9, 1)
    pts = [(start + timedelta(days=i), i * 0.1) for i in range(60)]
    png = render({"Мой портфель": pts, "S&P 500": [(d, v / 2) for d, v in pts]}, "Доходность: 3 месяца")
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and len(png) > 10_000
