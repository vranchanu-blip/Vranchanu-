"""Курсы валют Национального банка Румынии (BNR): официальный XML, без ключа."""
from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import date

import httpx

FX_URL = "https://www.bnr.ro/nbrfxrates10days.xml"
# Запасной официальный источник: справочные курсы ЕЦБ (в евро; MDL и UAH там нет).
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
USER_AGENT = "PersonalTelegramBot/1.0"
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FxRates:
    day: date
    rates: dict[str, float]        # сколько лей за 1 единицу валюты
    prev: dict[str, float]         # то же за предыдущий день публикации
    source: str = "BNR"            # BNR — Нацбанк Румынии, ECB — Европейский центробанк

    def ron(self, cur: str) -> float | None:
        return 1.0 if cur == "RON" else self.rates.get(cur)

    def cross(self, base: str, quote: str, prev: bool = False) -> float | None:
        """Сколько `quote` за 1 `base` (через лей)."""
        table = self.prev if prev else self.rates
        b = 1.0 if base == "RON" else table.get(base)
        q = 1.0 if quote == "RON" else table.get(quote)
        return b / q if b and q else None

    def change(self, base: str, quote: str) -> float | None:
        now, before = self.cross(base, quote), self.cross(base, quote, prev=True)
        return (now / before - 1) * 100 if now and before else None


def parse_fx(xml_text: str) -> FxRates:
    root = ET.fromstring(xml_text)
    cubes = []
    for cube in root.iter():
        if not cube.tag.endswith("Cube") or not cube.get("date"):
            continue
        rates = {}
        for rate in cube:
            if not rate.tag.endswith("Rate") or not rate.get("currency"):
                continue
            try:
                value = float((rate.text or "").strip())
            except ValueError:
                continue
            rates[rate.get("currency")] = value / float(rate.get("multiplier") or 1)
        cubes.append((date.fromisoformat(cube.get("date")), rates))
    if not cubes:
        raise ValueError("в ответе BNR нет курсов")
    cubes.sort(key=lambda c: c[0])
    day, rates = cubes[-1]
    prev = cubes[-2][1] if len(cubes) > 1 else {}
    return FxRates(day=day, rates=rates, prev=prev)


def parse_ecb(xml_text: str) -> FxRates:
    """Курсы ЕЦБ (единиц валюты за 1 EUR) → лей за 1 единицу, как у BNR."""
    root = ET.fromstring(xml_text)
    days = []
    for cube in root.iter():
        if not cube.tag.endswith("Cube") or not cube.get("time"):
            continue
        per_eur = {c.get("currency"): float(c.get("rate")) for c in cube if c.get("currency") and c.get("rate")}
        ron = per_eur.get("RON")
        if not ron:
            continue
        rates = {cur: ron / v for cur, v in per_eur.items() if v}
        rates["EUR"] = ron
        rates.pop("RON", None)
        days.append((date.fromisoformat(cube.get("time")), rates))
    if not days:
        raise ValueError("в ответе ЕЦБ нет курсов")
    days.sort(key=lambda d: d[0])
    return FxRates(day=days[-1][0], rates=days[-1][1], prev=days[-2][1] if len(days) > 1 else {}, source="ECB")


class FxClient:
    CACHE_TTL = 30 * 60  # BNR публикует курс раз в рабочий день, около 13:00 по Бухаресту

    def __init__(self, timeout: float = 20.0):
        self._http = httpx.AsyncClient(timeout=timeout, headers={"User-Agent": USER_AGENT},
                                       follow_redirects=True)
        self._cache: tuple[float, FxRates] | None = None

    async def latest(self) -> FxRates:
        if self._cache and time.monotonic() - self._cache[0] < self.CACHE_TTL:
            return self._cache[1]
        try:
            resp = await self._http.get(FX_URL)
            resp.raise_for_status()
            rates = parse_fx(resp.text)
        except Exception as exc:  # noqa: BLE001 — сайт BNR бывает недоступен: берём курсы ЕЦБ
            log.warning("BNR rates failed (%r), using ECB", exc)
            resp = await self._http.get(ECB_URL)
            resp.raise_for_status()
            rates = parse_ecb(resp.text)
        self._cache = (time.monotonic(), rates)
        return rates

    async def close(self) -> None:
        await self._http.aclose()


# (из, в, флаг, знаков после запятой)
PAIRS = [
    ("EUR", "RON", "🇪🇺", 4),
    ("USD", "RON", "🇺🇸", 4),
    ("EUR", "USD", "🇪🇺", 4),
    ("EUR", "MDL", "🇲🇩", 2),
    ("EUR", "UAH", "🇺🇦", 2),
    ("USD", "UAH", "🇺🇦", 2),
]
SYMBOL = {"RON": "lei", "USD": "$", "EUR": "€", "MDL": "MDL", "UAH": "₴"}
