"""Модуль «Портфель»: рынки (индексы, сырьё, крипта) и портфель Interactive Brokers."""
from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from html import escape
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton as Btn,
    InlineKeyboardMarkup,
    InputMediaPhoto,
    Message,
)

from bot.core.registry import AppContext, Module
from bot.core.usertz import user_zone
from bot.db import utcnow
from bot.modules.portfolio.ibkr import IbkrClient, IbkrError, Portfolio, parse_statement
from bot.modules.portfolio.alerts import setup_alerts
from bot.modules.portfolio.chart import ensure_installed as ensure_charts, render as render_chart
from bot.modules.portfolio.fx import PAIRS, SYMBOL as FX_SYMBOL, FxClient, FxRates
from bot.modules.portfolio.history import PERIODS, load_levels, period_start, relative, save_history
from bot.modules.portfolio.screener import collect as collect_etfs, render as render_etfs
from bot.modules.portfolio.market import GROUPS, Instrument, MarketClient, Quote

log = logging.getLogger(__name__)

TZ = ZoneInfo("Europe/Bucharest")
MAX_POSITIONS = 20
STALE_NOTE = "⏳ <i>IBKR сейчас не отвечает — показан последний полученный отчёт.</i>"
CUR_SIGN = {"USD": "$", "EUR": "€", "GBP": "£", "CHF": "CHF", "RON": "lei"}

IBKR_HELP = (
    "🏦 <b>Подключение Interactive Brokers</b>\n\n"
    "Бот читает отчёт IBKR <b>только на чтение</b>: позиции и наличные. "
    "Покупать, продавать или выводить деньги он не может.\n\n"
    "<b>1. Отчёт (Flex Query)</b>\n"
    "Кабинет IBKR (сайт) → <b>Performance &amp; Reports → Flex Queries</b> → "
    "<b>Activity Flex Query</b> → «<b>+</b>».\n"
    "• Название: <code>bot</code>\n"
    "• Разделы: <b>Account Information</b>, <b>Open Positions</b> (вариант <i>Summary</i>), "
    "<b>Cash Report</b> — в каждом «Select All» → Save\n"
    "• Ещё разделы для движения портфеля: <b>Change in NAV</b> (Изменение в NAV) и "
    "<b>Net Asset Value (NAV) in Base</b> (NAV в базовой валюте), "
    "<b>Cash Transactions</b> (Денежные операции — чтобы пополнения не искажали доходность)\n"
    "• Format: <b>XML</b>, Period: <b>Year to Date</b> (С начала года)\n"
    "• Save → запомните <b>Query ID</b> (число).\n\n"
    "<b>2. Токен</b>\n"
    "На той же странице: <b>Flex Web Service Configuration</b> (⚙️) → включите → "
    "<b>Generate New Token</b> (срок — 1 год) → скопируйте.\n\n"
    "<b>3.</b> Нажмите «🔗 Подключить» и отправьте боту токен, затем Query ID.\n"
    "<i>Токен не присылайте никому, кроме бота. Бот сразу удалит сообщение с ним.</i>"
)


class IbkrSetup(StatesGroup):
    token = State()
    query = State()


def num(value: float, digits: int = 2) -> str:
    """6512.3456 -> «6 512,35»."""
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def qty(value: float) -> str:
    return num(value, 0) if value == int(value) else num(value, 4).rstrip("0").rstrip(",")


def change(value: float | None) -> str:
    if value is None:
        return "—"
    mark = "🟢" if value > 0 else "🔴" if value < 0 else "⚪"
    sign = "+" if value > 0 else ""
    return f"{mark} <b>{sign}{num(value)}%</b>"


def money(value: float, cur: str) -> str:
    sign = "+" if value > 0 else ""
    return f"{sign}{num(value)} {cur}"


def portfolio_block(pf: Portfolio | Exception | None) -> list[str]:
    """Строка «Мой портфель» для экрана рынков."""
    if pf is None:
        return []
    if isinstance(pf, Exception):
        return ["💼 <b>Мой портфель</b> — нет данных", ""]
    cur = escape(CUR_SIGN.get(pf.base, pf.base))
    value = pf.day_value_change
    ret = pf.day_return
    lines = [f"💼 <b>Мой портфель</b>  <code>{num(pf.total, 0)}</code> <i>{cur}</i>"]
    if value:
        mark = "🟢" if value[1] > 0 else "🔴" if value[1] < 0 else "⚪"
        lines.append(f"Стоимость за день ({value[0]:%d.%m}): {mark} <b>{money(value[1], cur)}</b>")
    else:
        lines.append("Стоимость за день: —")
    lines += [
        f"Доходность за день: {change(ret[1])}" if ret else "Доходность за день: —",
        f"Доходность с начала года: {change(pf.ytd_pct)}",
    ]
    if pf.stale:
        lines.append(f"<i>⏳ IBKR сейчас не отвечает — данные на {pf.as_of:%d.%m}</i>" if pf.as_of
                     else "<i>⏳ IBKR сейчас не отвечает — показаны прошлые данные</i>")
    elif not value or not ret or pf.ytd_pct is None:
        lines.append("<i>⚙️ нужна настройка отчёта IBKR — см. «🏦 Мой портфель IBKR»</i>")
    return lines + [""]


def render_markets(
    groups: list[tuple[str, bool, list[tuple[Instrument, Quote | Exception]]]],
    portfolio: Portfolio | Exception | None = None,
    tz: ZoneInfo = TZ,
) -> str:
    lines: list[str] = []
    us_open: bool | None = None
    for index, (title, us_market, items) in enumerate(groups):
        if index == 1:
            lines += portfolio_block(portfolio)
        lines += [title, ""]
        for inst, q in items:
            name = escape(inst.name)
            if isinstance(q, Exception):
                lines += [f"{inst.icon} <b>{name}</b> — нет данных", ""]
                continue
            if us_market:
                us_open = bool(us_open) or q.is_open
            unit = f" <i>{escape(inst.unit)}</i>" if inst.unit else ""
            lines += [
                f"{inst.icon} <b>{name}</b>  <code>{num(q.price)}</code>{unit}",
                f"За день ({q.market_date:%d.%m}): {change(q.day_pct)}",
                f"С начала года: {change(q.ytd_pct)}",
                "",
            ]
    if us_open is not None:
        lines.append("<i>" + ("🟢 биржа США: торги идут" if us_open
                              else "🌙 биржа США закрыта — цены последнего закрытия") + "</i>")
    lines.append(f"<i>Yahoo Finance, задержка до 15 мин · обновлено {datetime.now(tz):%H:%M}</i>")
    return "\n".join(lines)


def mask(account: str) -> str:
    return account[:1] + "•••" + account[-4:] if len(account) > 5 else account


def table(pf: Portfolio) -> str:
    """Позиции моноширинной таблицей: ровные колонки, влезает в ширину телефона."""
    rows = [("Тикер", "Сумма", "Доля", "Итог")]
    for p in pf.positions[:MAX_POSITIONS]:
        share = f"{num(p.value_base / pf.total * 100, 1)}%" if pf.total else "—"
        pnl = p.pnl_pct
        rows.append((
            p.symbol[:6],
            num(p.value_base, 0),
            share,
            "—" if pnl is None else f"{'+' if pnl > 0 else ''}{num(pnl, 1)}%",
        ))
    widths = [max(len(r[i]) for r in rows) for i in range(4)]
    lines = []
    for i, r in enumerate(rows):
        lines.append(f"{r[0]:<{widths[0]}}  {r[1]:>{widths[1]}}  {r[2]:>{widths[2]}}  {r[3]:>{widths[3]}}")
        if i == 0:
            lines.append("─" * len(lines[0]))
    return "<pre>" + escape("\n".join(lines)) + "</pre>"


def render_ibkr(pf: Portfolio) -> str:
    cur = escape(CUR_SIGN.get(pf.base, pf.base))
    head = "🏦 <b>Портфель IBKR</b>"
    if pf.accounts:
        head += f" · {', '.join(mask(a) for a in pf.accounts)}"
    lines = [head]
    if pf.as_of:
        lines.append(f"📅 <i>на конец дня {pf.as_of:%d.%m.%Y}</i>")

    lines += ["", f"💰 <b>{num(pf.total)} {cur}</b>"]
    branch = [f"📈 Бумаги: {num(pf.positions_value)} {cur}"]
    if pf.cash is not None:
        branch.append(f"💵 Наличные: {num(pf.cash)} {cur}")
    lines += [("└ " if i == len(branch) - 1 else "├ ") + b for i, b in enumerate(branch)]

    if pf.cost:
        pct_total = pf.pnl / pf.cost * 100
        mark = "🟢" if pf.pnl > 0 else "🔴" if pf.pnl < 0 else "⚪"
        sign = "+" if pf.pnl > 0 else ""
        lines += ["", f"{mark} Результат: <b>{sign}{num(pf.pnl)} {cur}</b> ({sign}{num(pct_total)}%)"]


    if pf.positions:
        lines += ["", f"📋 <b>Позиции · {len(pf.positions)}</b>", table(pf)]
        if len(pf.positions) > MAX_POSITIONS:
            lines.append(f"<i>…и ещё {len(pf.positions) - MAX_POSITIONS}</i>")
    else:
        lines += ["", "Открытых позиций нет."]
    lines.append(f"<i>Сумма в {cur} · итог — к цене покупки · отчёт IBKR обновляется раз в день</i>")
    return "\n".join(lines)


def fx_lines(fx: FxRates, compact: bool = False) -> list[str]:
    pairs = PAIRS[:2] if compact else PAIRS
    lines = []
    for base, quote, flag, digits in pairs:
        value = fx.cross(base, quote)
        if value is None:
            continue
        ch = fx.change(base, quote)
        delta = f"  {change(ch)}" if ch is not None and not compact else ""
        lines.append(f"{flag} 1 {base} = <b>{num(value, digits)}</b> {escape(FX_SYMBOL.get(quote, quote))}{delta}")
    return lines


def render_fx(fx: FxRates) -> str:
    if fx.source == "ECB":
        head = f"💱 <b>Курсы валют</b> · ЕЦБ, {fx.day:%d.%m.%Y}"
        main = ("Лей, доллар и евро — справочный курс Европейского центробанка "
                "(сайт Нацбанка Румынии сейчас не ответил)")
    else:
        head = f"💱 <b>Курсы валют</b> · НБР Румынии, {fx.day:%d.%m.%Y}"
        main = "Лей, доллар и евро — официальный курс Национального банка Румынии"
    uah = (f"гривна — официальный курс Национального банка Украины на {fx.nbu_day:%d.%m.%Y}"
           if fx.nbu_day else "курс гривны сейчас недоступен")
    note = (f"<i>{main}; {uah}. Изменение — к предыдущему курсу. В банках и обменниках курс будет другим.</i>")
    return "\n".join([head, "", *fx_lines(fx), "", note])


def compact_market_lines(quotes: dict[str, Quote | Exception], pf: Portfolio | Exception | None,
                         with_ytd: bool = True) -> list[str]:
    """Короткие строки для брифинга и вечерней сводки."""
    lines = []
    for title, _, items in GROUPS:
        for inst in items:
            q = quotes.get(inst.symbol)
            if isinstance(q, Quote):
                ytd = f" · с н.г. {change(q.ytd_pct)}" if with_ytd else ""
                lines.append(f"{inst.icon} {escape(inst.name)}: {change(q.day_pct)}{ytd}")
            else:
                lines.append(f"{inst.icon} {escape(inst.name)}: нет данных")
        if title.startswith("📊") and isinstance(pf, Portfolio):
            ret = pf.day_return
            day = f"{change(ret[1])} ({ret[0]:%d.%m})" if ret else "—"
            ytd = f" · с н.г. {change(pf.ytd_pct)}" if with_ytd else ""
            lines.append(f"💼 Мой портфель: {day}{ytd}")
    return lines


def kb(*rows: list[Btn]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[r for r in rows if r])


async def safe_edit(call: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
    try:
        await call.message.edit_text(text, reply_markup=markup)
    except TelegramBadRequest as exc:
        if "not modified" not in str(exc):
            raise


def setup(ctx: AppContext) -> Module:
    router = Router(name="portfolio")
    market = MarketClient()
    ibkr = IbkrClient()
    fx_client = FxClient()
    ctx.shutdown += [market.close, ibkr.close, fx_client.close]
    ctx.background.append(ensure_charts)  # поставить библиотеку графиков заранее, в фоне
    setup_alerts(router, ctx, market)

    markets_kb = kb(
        [Btn(text="🔄 Обновить", callback_data="pf:refresh")],
        [Btn(text="📈 График", callback_data="pf:chart:3m"), Btn(text="🔔 Тревоги", callback_data="pf:al")],
        [Btn(text="💱 Курсы валют", callback_data="pf:fx"), Btn(text="🔍 Обзор ETF", callback_data="pf:etf")],
        [Btn(text="🏦 Мой портфель IBKR", callback_data="pf:ibkr")],
        [Btn(text="🏠 Главное меню", callback_data="core:main")],
    )

    async def load_portfolio(user_id: int, row, fresh: bool = False) -> Portfolio:
        """Свежий отчёт IBKR; если IBKR не ответил — последний удачный, помеченный как устаревший."""
        key = f"ibkr_last:{user_id}"
        try:
            pf = await ibkr.portfolio(row["token"], row["query_id"], fresh=fresh)
        except Exception as exc:  # noqa: BLE001
            log.warning("ibkr fetch failed: %r", exc)
            saved = await ctx.db.get_kv(key)
            if not saved:
                raise
            pf = parse_statement(saved)
            pf.stale = True
            pf.error = str(exc) if isinstance(exc, IbkrError) else None
            return pf
        if pf.raw:
            await ctx.db.set_kv(key, pf.raw)
        await save_history(ctx.db, user_id, pf)
        return pf

    async def my_portfolio(user_id: int) -> Portfolio | Exception | None:
        row = await creds(user_id)
        if not row:
            return None
        try:
            return await load_portfolio(user_id, row)
        except Exception as exc:  # noqa: BLE001
            return exc

    async def markets_view(user_id: int) -> str:
        instruments = [inst for _, _, items in GROUPS for inst in items]
        quotes_list, pf = await asyncio.gather(
            market.quotes([i.symbol for i in instruments]), my_portfolio(user_id)
        )
        quotes = dict(zip((i.symbol for i in instruments), quotes_list))
        for symbol, q in quotes.items():
            if isinstance(q, Exception):
                log.warning("quote %s failed: %r", symbol, q)
        return render_markets(
            [(title, us, [(inst, quotes[inst.symbol]) for inst in items]) for title, us, items in GROUPS],
            pf,
            await user_zone(ctx.db, user_id),
        )

    async def creds(user_id: int):
        return await ctx.db.fetchone("SELECT token, query_id FROM ibkr_accounts WHERE user_id = ?", (user_id,))

    async def ibkr_view(user_id: int, fresh: bool = False) -> tuple[str, InlineKeyboardMarkup]:
        row = await creds(user_id)
        if not row:
            return IBKR_HELP, kb(
                [Btn(text="🔗 Подключить", callback_data="pf:ibkr:setup")],
                [Btn(text="⬅️ Рынки", callback_data="m:portfolio")],
            )
        markup = kb(
            [Btn(text="🔄 Обновить", callback_data="pf:ibkr:refresh"),
             Btn(text="⚙️ Отключить", callback_data="pf:ibkr:off")],
            [Btn(text="⬅️ Рынки", callback_data="m:portfolio")],
        )
        try:
            pf = await load_portfolio(user_id, row, fresh=fresh)
        except IbkrError as exc:
            return f"⚠️ {escape(str(exc))}", markup
        except Exception:  # noqa: BLE001
            log.exception("ibkr fetch failed")
            return "⚠️ Не удалось получить отчёт IBKR. Попробуйте позже.", markup
        text = render_ibkr(pf)
        if pf.stale:
            reason = f"\n<i>Причина: {escape(pf.error)}</i>" if pf.error else ""
            text = STALE_NOTE + reason + "\n\n" + text
        return text, markup

    # ---------- график: портфель против индексов ----------
    def chart_kb(active: str) -> InlineKeyboardMarkup:
        return kb(
            [Btn(text=("• " if k == active else "") + title, callback_data=f"pf:chart:{k}")
             for k, (title, _) in PERIODS.items()],
            [Btn(text="⬅️ Рынки", callback_data="pf:back")],
        )

    async def build_chart(user_id: int, key: str) -> tuple[bytes, str] | str:
        pf = await my_portfolio(user_id)
        today = datetime.now(TZ).date()
        start = period_start(key, today)
        series: dict[str, list] = {}
        notes = []
        if pf is not None:
            levels = await load_levels(ctx.db, user_id)
            points = relative(levels, start)
            if points:
                series["Мой портфель"] = points
                if levels[0][0] > start:
                    notes.append(f"история портфеля в боте — с {levels[0][0]:%d.%m.%Y}")
        for symbol, name in (("^GSPC", "S&P 500"), ("^NDX", "Nasdaq-100")):
            try:
                bars = await market.history(symbol)
            except Exception as exc:  # noqa: BLE001
                log.warning("history %s failed: %r", symbol, exc)
                continue
            points = relative(bars, start)
            if points:
                series[name] = points
        if not series:
            return "⚠️ Нет данных для графика. Попробуйте позже."
        title, _ = PERIODS[key]
        png = await asyncio.to_thread(render_chart, series, f"Доходность: {title}")
        lines = [f"📈 <b>Доходность — {title}</b>"]
        for name, points in series.items():
            icon = "💼" if "портфель" in name else "🇺🇸"
            lines.append(f"{icon} {escape(name)}: {change(points[-1][1])}")
        lines.append("<i>Портфель — без учёта пополнений и выводов.</i>")
        if notes:
            lines.append("<i>" + "; ".join(notes) + "</i>")
        return png, "\n".join(lines)

    @router.callback_query(F.data.startswith("pf:chart:"))
    async def chart(call: CallbackQuery) -> None:
        key = call.data.rsplit(":", 1)[1]
        if key not in PERIODS:
            await call.answer()
            return
        if not await ensure_charts():
            await call.answer("Графики ещё устанавливаются на сервере — попробуйте через пару минут.",
                              show_alert=True)
            return
        await call.answer("Рисую график…")
        result = await build_chart(call.from_user.id, key)
        if isinstance(result, str):
            await call.message.answer(result)
            return
        png, caption = result
        photo = BufferedInputFile(png, filename="chart.png")
        if call.message.photo:
            try:
                await call.message.edit_media(InputMediaPhoto(media=photo, caption=caption), reply_markup=chart_kb(key))
                return
            except TelegramBadRequest:
                pass
        await call.message.answer_photo(photo, caption=caption, reply_markup=chart_kb(key))

    @router.message(Command("chart"))
    async def chart_cmd(message: Message) -> None:
        if not await ensure_charts():
            await message.answer("Графики ещё устанавливаются на сервере — попробуйте через пару минут.")
            return
        result = await build_chart(message.from_user.id, "3m")
        if isinstance(result, str):
            await message.answer(result)
            return
        png, caption = result
        await message.answer_photo(BufferedInputFile(png, filename="chart.png"), caption=caption,
                                   reply_markup=chart_kb("3m"))

    @router.callback_query(F.data == "pf:back")
    async def back_from_photo(call: CallbackQuery, state: FSMContext) -> None:
        """Из сообщения-картинки текст не отредактировать — присылаем рынки новым сообщением."""
        await state.clear()
        await call.answer()
        text = await markets_view(call.from_user.id)
        if call.message.photo:
            await call.message.answer(text, reply_markup=markets_kb)
        else:
            await safe_edit(call, text, markets_kb)

    # ---------- курсы валют ----------
    async def fx_view() -> str:
        try:
            return render_fx(await fx_client.latest())
        except Exception as exc:  # noqa: BLE001
            log.warning("fx failed: %r", exc)
            return "⚠️ Не удалось получить курсы Нацбанка Румынии. Попробуйте позже."

    fx_kb = kb([Btn(text="⬅️ Рынки", callback_data="pf:back")])

    @router.callback_query(F.data == "pf:fx")
    async def fx(call: CallbackQuery) -> None:
        await call.answer()
        await safe_edit(call, await fx_view(), fx_kb)

    @router.message(Command("fx"))
    async def fx_cmd(message: Message) -> None:
        await message.answer(await fx_view(), reply_markup=fx_kb)

    # ---------- обзор ETF ----------
    async def etf_text(user_id: int) -> str:
        items, pf = await asyncio.gather(collect_etfs(market.history), my_portfolio(user_id))
        mine = {p.symbol for p in pf.positions} if isinstance(pf, Portfolio) else set()
        return render_etfs(items, mine)

    @router.callback_query(F.data == "pf:etf")
    async def etf(call: CallbackQuery) -> None:
        await call.answer("Собираю данные по фондам…")
        await safe_edit(call, await etf_text(call.from_user.id), fx_kb)

    @router.message(Command("etf"))
    async def etf_cmd(message: Message) -> None:
        await message.answer(await etf_text(message.from_user.id), reply_markup=fx_kb)

    ctx.state["etf.text"] = etf_text

    # ---------- данные для других разделов (брифинг, вечерняя сводка) ----------
    async def snapshot(user_id: int) -> tuple[dict[str, Quote | Exception], Portfolio | Exception | None]:
        instruments = [inst for _, _, items in GROUPS for inst in items]
        quotes_list, pf = await asyncio.gather(
            market.quotes([i.symbol for i in instruments]), my_portfolio(user_id)
        )
        return dict(zip((i.symbol for i in instruments), quotes_list)), pf

    ctx.state["markets.snapshot"] = snapshot
    ctx.state["markets.portfolio"] = my_portfolio
    ctx.state["markets.lines"] = compact_market_lines
    ctx.state["fx.latest"] = fx_client.latest
    ctx.state["fx.lines"] = fx_lines

    # ---------- рынки ----------
    @router.callback_query(F.data.in_({"m:portfolio", "pf:refresh"}))
    async def show(call: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await safe_edit(call, await markets_view(call.from_user.id), markets_kb)
        await call.answer("Обновлено" if call.data == "pf:refresh" else None)

    @router.message(Command("market"))
    async def market_cmd(message: Message) -> None:
        await message.answer(await markets_view(message.from_user.id), reply_markup=markets_kb)

    # ---------- IBKR ----------
    @router.callback_query(F.data.in_({"pf:ibkr", "pf:ibkr:refresh"}))
    async def ibkr_show(call: CallbackQuery) -> None:
        await call.answer("Загружаю отчёт IBKR…")
        await safe_edit(call, *await ibkr_view(call.from_user.id, fresh=call.data.endswith("refresh")))

    @router.message(Command("ibkr"))
    async def ibkr_cmd(message: Message) -> None:
        text, markup = await ibkr_view(message.from_user.id)
        await message.answer(text, reply_markup=markup)

    @router.callback_query(F.data == "pf:ibkr:setup")
    async def setup_start(call: CallbackQuery, state: FSMContext) -> None:
        await state.set_state(IbkrSetup.token)
        await safe_edit(call, "🔑 Отправьте <b>токен</b> Flex Web Service (длинный набор цифр).\n/cancel — отмена",
                        kb([Btn(text="⬅️ Назад", callback_data="pf:ibkr")]))
        await call.answer()

    @router.message(IbkrSetup.token, F.text, ~F.text.startswith("/"))
    async def setup_token(message: Message, state: FSMContext) -> None:
        token = message.text.strip()
        try:
            await message.delete()  # не держим токен в истории чата
        except TelegramBadRequest:
            pass
        if not token.isalnum() or len(token) < 10:
            await message.answer("Не похоже на токен IBKR. Скопируйте его ещё раз целиком.")
            return
        await state.update_data(token=token)
        await state.set_state(IbkrSetup.query)
        await message.answer("✅ Токен получен (сообщение с ним удалено).\nТеперь отправьте <b>Query ID</b> — номер отчёта.")

    @router.message(IbkrSetup.query, F.text, ~F.text.startswith("/"))
    async def setup_query(message: Message, state: FSMContext) -> None:
        query_id = message.text.strip()
        if not query_id.isdigit():
            await message.answer("Query ID — это число, например <code>123456</code>.")
            return
        token = (await state.get_data())["token"]
        await state.clear()
        note = await message.answer("⏳ Проверяю: запрашиваю отчёт у IBKR, это до минуты…")
        try:
            pf = await ibkr.portfolio(token, query_id, fresh=True)
        except IbkrError as exc:
            await note.edit_text(f"⚠️ {escape(str(exc))}\n\nПроверьте токен и Query ID и подключите заново.",
                                 reply_markup=kb([Btn(text="🔗 Подключить заново", callback_data="pf:ibkr:setup")]))
            return
        except Exception:  # noqa: BLE001
            log.exception("ibkr setup fetch failed")
            await note.edit_text("⚠️ IBKR не ответил. Попробуйте позже.",
                                 reply_markup=kb([Btn(text="🔗 Подключить заново", callback_data="pf:ibkr:setup")]))
            return
        await ctx.db.execute(
            "INSERT INTO ibkr_accounts(user_id, token, query_id, updated_at) VALUES(?, ?, ?, ?) "
            "ON CONFLICT(user_id) DO UPDATE SET token = excluded.token, query_id = excluded.query_id, "
            "updated_at = excluded.updated_at",
            (message.from_user.id, token, query_id, utcnow()),
        )
        _, markup = await ibkr_view(message.from_user.id)
        await note.edit_text("✅ <b>IBKR подключён</b>\n\n" + render_ibkr(pf), reply_markup=markup)

    @router.callback_query(F.data == "pf:ibkr:off")
    async def off_ask(call: CallbackQuery) -> None:
        await safe_edit(call, "Отключить IBKR? Бот удалит сохранённый токен.",
                        kb([Btn(text="⚙️ Да, отключить", callback_data="pf:ibkr:offok"),
                            Btn(text="Отмена", callback_data="pf:ibkr")]))
        await call.answer()

    @router.callback_query(F.data == "pf:ibkr:offok")
    async def off(call: CallbackQuery) -> None:
        row = await creds(call.from_user.id)
        if row:
            ibkr.forget(row["token"], row["query_id"])
        await ctx.db.execute("DELETE FROM ibkr_accounts WHERE user_id = ?", (call.from_user.id,))
        await ctx.db.execute("DELETE FROM kv WHERE key = ?", (f"ibkr_last:{call.from_user.id}",))
        await safe_edit(call, *await ibkr_view(call.from_user.id))
        await call.answer("IBKR отключён. Токен можно отозвать в кабинете IBKR.")

    return Module(key="portfolio", title="📈 Рынки", router=router)
