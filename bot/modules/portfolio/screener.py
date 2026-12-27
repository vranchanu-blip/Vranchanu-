"""Ежедневный обзор популярных ETF: лидеры и аутсайдеры, сильный тренд, сильно подешевевшие.

Только факты по ценам — не рекомендации: прошлое движение не говорит, что будет дальше.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import date
from html import escape

# (тикер, описание)
ETFS: list[tuple[str, str]] = [
    ("SPY", "S&P 500"), ("QQQ", "Nasdaq-100"), ("IWM", "Малые компании США"), ("DIA", "Dow Jones"),
    ("XLK", "Технологии"), ("SMH", "Полупроводники"), ("XLF", "Финансы"), ("XLV", "Здравоохранение"),
    ("XLE", "Энергетика"), ("XLI", "Промышленность"), ("XLY", "Товары не первой необходимости"),
    ("XLP", "Товары первой необходимости"), ("XLU", "Коммунальные услуги"), ("XLB", "Материалы"),
    ("XLRE", "Недвижимость"), ("XLC", "Связь и медиа"), ("ITA", "Оборона"), ("ICLN", "Чистая энергия"),
    ("ARKK", "Инновации (ARK)"),
    ("VGK", "Европа"), ("EWJ", "Япония"), ("MCHI", "Китай"), ("INDA", "Индия"), ("EEM", "Развивающиеся рынки"),
    ("EWZ", "Бразилия"),
    ("TLT", "Облигации США 20+ лет"), ("IEF", "Облигации США 7–10 лет"), ("LQD", "Корпоративные облигации"),
    ("HYG", "Высокодоходные облигации"),
    ("GLD", "Золото"), ("SLV", "Серебро"), ("USO", "Нефть"), ("DBA", "Сельхозтовары"), ("IBIT", "Биткоин"),
]
NAMES = dict(ETFS)


@dataclass(frozen=True)
class EtfStats:
    symbol: str
    day: date
    price: float
    day_pct: float
    week_pct: float | None       # 5 торговых дней
    m3_pct: float | None         # ~63 торговых дня
    from_high_pct: float         # от максимума за 52 недели (≤ 0)
    above_sma200: bool | None


def stats(symbol: str, bars: list[tuple[date, float]]) -> EtfStats | None:
    if len(bars) < 2:
        return None
    closes = [c for _, c in bars]
    price = closes[-1]

    def back(n: int) -> float | None:
        return (price / closes[-1 - n] - 1) * 100 if len(closes) > n else None

    year = closes[-252:]
    sma200 = sum(closes[-200:]) / 200 if len(closes) >= 200 else None
    return EtfStats(
        symbol=symbol, day=bars[-1][0], price=price,
        day_pct=back(1) or 0.0, week_pct=back(5), m3_pct=back(63),
        from_high_pct=(price / max(year) - 1) * 100,
        above_sma200=(price > sma200) if sma200 else None,
    )


async def collect(history, limit: int = 2) -> list[EtfStats]:
    """history(symbol) -> бары. Запросы — не больше `limit` одновременно."""
    sem = asyncio.Semaphore(limit)

    async def one(symbol: str) -> EtfStats | None:
        async with sem:
            try:
                return stats(symbol, await history(symbol))
            except Exception:  # noqa: BLE001 — нет данных по одному фонду не мешает остальным
                return None

    results = await asyncio.gather(*(one(s) for s, _ in ETFS))
    return [r for r in results if r]


def _pct(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{'+' if v > 0 else ''}{v:.1f}%".replace(".", ",")


def _line(s: EtfStats, value: float | None, mine: set[str]) -> str:
    mark = " 💼" if s.symbol in mine else ""
    icon = "🟢" if (value or 0) > 0 else "🔴" if (value or 0) < 0 else "⚪"
    return f"{icon} <code>{s.symbol:<5}</code> {_pct(value)} · {escape(NAMES.get(s.symbol, s.symbol))}{mark}"


def render(items: list[EtfStats], mine: set[str] | None = None) -> str:
    mine = mine or set()
    if not items:
        return "⚠️ Не удалось получить данные по фондам. Попробуйте позже."
    day = max(s.day for s in items)
    by_day = sorted(items, key=lambda s: s.day_pct, reverse=True)
    weekly = [s for s in items if s.week_pct is not None]
    by_week = sorted(weekly, key=lambda s: s.week_pct, reverse=True)
    trend = sorted(
        [s for s in items if s.above_sma200 and s.from_high_pct >= -3],
        key=lambda s: s.m3_pct or 0, reverse=True,
    )[:6]
    cheap = sorted([s for s in items if s.from_high_pct <= -20], key=lambda s: s.from_high_pct)[:6]

    n = len(items)
    word = "фонд" if n % 10 == 1 and n % 100 != 11 else "фонда" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "фондов"
    lines = [f"🔍 <b>Обзор ETF</b> · торги {day:%d.%m} · {n} {word}", ""]
    lines += ["<b>📅 Лидеры дня</b>", *[_line(s, s.day_pct, mine) for s in by_day[:3]],
              "<b>Слабее всех за день</b>", *[_line(s, s.day_pct, mine) for s in by_day[-3:][::-1]], ""]
    if by_week:
        lines += ["<b>🗓 Лидеры недели</b>", *[_line(s, s.week_pct, mine) for s in by_week[:3]],
                  "<b>Слабее всех за неделю</b>", *[_line(s, s.week_pct, mine) for s in by_week[-3:][::-1]], ""]
    lines.append("<b>🚀 Сильный тренд</b> <i>(выше средней за 200 дней, у максимума года; за 3 мес.)</i>")
    lines += [_line(s, s.m3_pct, mine) for s in trend] or ["<i>сейчас таких нет</i>"]
    lines += ["", "<b>📉 Сильно подешевели</b> <i>(от максимума за год)</i>"]
    lines += [_line(s, s.from_high_pct, mine) for s in cheap] or ["<i>сейчас таких нет — все в пределах 20% от максимума</i>"]
    lines += ["", ("💼 — есть в вашем портфеле. " if mine & {s.symbol for s in items} else "")
              + "<i>Это факты о прошлом движении цен, а не совет: рост или падение в прошлом "
                "не означает, что так будет дальше.</i>"]
    return "\n".join(lines)
