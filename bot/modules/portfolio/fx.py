"""Курсы валют Национального банка Румынии (BNR): официальный XML, без ключа."""
from __future__ import annotations

import logging
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field, replace
from datetime import timedelta
from datetime import date, datetime

import httpx

FX_URL = "https://www.bnr.ro/nbrfxrates10days.xml"
# Запасной официальный источник: справочные курсы ЕЦБ (в евро; MDL и UAH там нет).
ECB_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-hist-90d.xml"
# Гривна — по официальному курсу Национального банка Украины (гривен за 1 единицу валюты).
NBU_URL = "https://bank.gov.ua/NBUStatService/v1/statdirectory/exchange"
USER_AGENT = "PersonalTelegramBot/1.0"
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class FxRates:
    day: date
    rates: dict[str, float]        # сколько лей за 1 единицу валюты
    prev: dict[str, float]         # то же за предыдущий день публикации
    source: str = "BNR"            # BNR — Нацбанк Румынии, ECB — Европейский центробанк
    direct: dict[tuple[str, str], float] = field(default_factory=dict)       # прямые курсы (НБУ)
    prev_direct: dict[tuple[str, str], float] = field(default_factory=dict)
    nbu_day: date | None = None

    def ron(self, cur: str) -> float | None:
        return 1.0 if cur == "RON" else self.rates.get(cur)

    def cross(self, base: str, quote: str, prev: bool = False) -> float | None:
        """Сколько `quote` за 1 `base` (через лей)."""
        direct = self.prev_direct if prev else self.direct
        if (base, quote) in direct:
            return direct[(base, quote)]
        if (quote, base) in direct:
            return 1 / direct[(quote, base)]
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


def parse_nbu(payload: list[dict]) -> tuple[date, dict[str, float]]:
    """Ответ НБУ → (дата курса, {валюта: гривен за 1 единицу})."""
    rates, day = {}, None
    for row in payload:
        try:
            rates[row["cc"]] = float(row["rate"])
            day = datetime.strptime(row["exchangedate"], "%d.%m.%Y").date()
        except (KeyError, TypeError, ValueError):
            continue
    if not rates or day is None:
        raise ValueError("в ответе НБУ нет курсов")
    return day, rates


def with_uah(fx: FxRates, day: date, now: dict[str, float], before: dict[str, float]) -> FxRates:
    """Добавить прямые курсы гривны от НБУ к USD, EUR и RON."""
    def pairs(t: dict[str, float]) -> dict[tuple[str, str], float]:
        return {(cur, "UAH"): t[cur] for cur in ("USD", "EUR", "RON") if t.get(cur)}
    return replace(fx, direct=pairs(now), prev_direct=pairs(before), nbu_day=day)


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
        try:
            rates = await self._add_uah(rates)
        except Exception as exc:  # noqa: BLE001 — без гривны, остальное покажем
            log.warning("NBU rates failed: %r", exc)
        self._cache = (time.monotonic(), rates)
        return rates

    async def _nbu(self, day: date | None = None) -> tuple[date, dict[str, float]]:
        params = {"json": ""}
        if day:
            params["date"] = day.strftime("%Y%m%d")
        resp = await self._http.get(NBU_URL, params=params)
        resp.raise_for_status()
        return parse_nbu(resp.json())

    async def _add_uah(self, fx: FxRates) -> FxRates:
        day, now = await self._nbu()
        before: dict[str, float] = {}
        for back in range(1, 6):  # предыдущий день, когда курс был другим (выходные пропускаем)
            prev_day, prev = await self._nbu(day - timedelta(days=back))
            if prev != now or back == 5:
                before = prev
                break
        return with_uah(fx, day, now, before)

    async def close(self) -> None:
        await self._http.aclose()


# (из, в, флаг, знаков после запятой)
PAIRS = [
    ("USD", "RON", "🇺🇸", 4),
    ("EUR", "RON", "🇪🇺", 4),
    ("RON", "UAH", "🇷🇴", 3),
    ("USD", "UAH", "🇺🇸", 2),
    ("EUR", "UAH", "🇪🇺", 2),
    ("EUR", "USD", "🇪🇺", 4),
    ("USD", "EUR", "🇺🇸", 4),
]
SYMBOL = {"RON": "lei", "USD": "$", "EUR": "€", "UAH": "₴"}
