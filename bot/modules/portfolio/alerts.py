"""Ценовые тревоги: «серебро ниже 40», «S&P упал за день больше 2%» и т. п."""
from __future__ import annotations

import asyncio
import logging
import re
import time
from html import escape

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup, Message

from bot.core.registry import AppContext
from bot.db import utcnow
from bot.modules.portfolio.market import GROUPS, Instrument, MarketClient, Quote

log = logging.getLogger(__name__)

INSTRUMENTS: list[Instrument] = [inst for _, _, items in GROUPS for inst in items]
BY_SYMBOL = {i.symbol: i for i in INSTRUMENTS}
KINDS = {
    "above": "Цена выше",
    "below": "Цена ниже",
    "up": "Рост за день, %",
    "down": "Падение за день, %",
}
MAX_ALERTS = 20
CHECK_EVERY = 5 * 60
PORTFOLIO = "PORTFOLIO"              # тревога на доходность портфеля IBKR за день
PORTFOLIO_EVERY = 60 * 60            # отчёт IBKR меняется раз в сутки — чаще не дёргаем
# Стандартный набор: (тикер, вид, порог)
PRESET = [
    ("^GSPC", "down", 2.0), ("^NDX", "down", 2.5),
    ("SI=F", "up", 4.0), ("SI=F", "down", 4.0),
    ("BZ=F", "up", 4.0), ("BZ=F", "down", 4.0),
    ("BTC-USD", "up", 6.0), ("BTC-USD", "down", 6.0),
]
PORTFOLIO_PRESET = (PORTFOLIO, "down", 2.0)
POSITIONS = "POSITIONS"              # каждая позиция портфеля: рост или падение за день
POSITIONS_PRESET = (POSITIONS, "move", 2.0)
MIN_POSITION_VALUE = 50.0            # совсем мелкие позиции не проверяем
# Валюта позиции IBKR → суффикс тикера на Yahoo (у американских бумаг суффикса нет)
YAHOO_SUFFIX = {"CHF": ".SW", "GBP": ".L", "EUR": ".DE", "CAD": ".TO", "JPY": ".T", "HKD": ".HK", "AUD": ".AX"}


def yahoo_symbol(symbol: str, currency: str) -> str:
    return symbol.replace(" ", "-") + YAHOO_SUFFIX.get(currency, "")
NUM_RE = re.compile(r"^\s*([0-9]+(?:[.,][0-9]+)?)\s*%?\s*$")


class AlertSetup(StatesGroup):
    value = State()


def fmt(value: float) -> str:
    digits = 0 if value >= 1000 else 2
    return f"{value:,.{digits}f}".replace(",", " ").replace(".", ",")


def describe(symbol: str, kind: str, value: float) -> str:
    inst = BY_SYMBOL.get(symbol)
    name = "💼 Мой портфель" if symbol == PORTFOLIO else escape(inst.name if inst else symbol)
    unit = f" {escape(inst.unit)}" if inst and inst.unit else ""
    if kind == "above":
        return f"{name}: цена выше {fmt(value)}{unit}"
    if kind == "below":
        return f"{name}: цена ниже {fmt(value)}{unit}"
    if symbol == POSITIONS:
        return f"📊 Каждая позиция портфеля: рост или падение за день от {fmt(value)}%"
    if kind == "up":
        return f"{name}: рост за день от {fmt(value)}%"
    return f"{name}: падение за день от {fmt(value)}%"


def triggered(kind: str, value: float, q: Quote) -> bool:
    if kind == "above":
        return q.price >= value
    if kind == "below":
        return q.price <= value
    if q.day_pct is None:
        return False
    return q.day_pct >= value if kind == "up" else q.day_pct <= -value


def kb(*rows: list[Btn]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[r for r in rows if r])


def setup_alerts(router: Router, ctx: AppContext, market: MarketClient) -> None:
    last_portfolio_check: dict[int, float] = {}

    async def edit(call: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
        try:
            await call.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if "not modified" not in str(exc):
                raise

    async def list_view(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
        rows = await ctx.db.fetchall(
            "SELECT * FROM price_alerts WHERE user_id = ? AND active = 1 ORDER BY id", (user_id,)
        )
        lines = ["🔔 <b>Ценовые тревоги</b>", ""]
        if rows:
            lines += [f"<b>{i}.</b> {describe(r['symbol'], r['kind'], r['value'])}" for i, r in enumerate(rows, 1)]
            lines += ["", "<i>Проверяю цены каждые 5 минут. «Выше/ниже» срабатывают один раз, "
                          "«рост/падение за день» — не чаще раза в торговый день. Нажмите 🗑 с номером, чтобы удалить.</i>"]
        else:
            lines.append("Тревог пока нет. Например: «серебро ниже 40 $» или «S&amp;P 500 упал за день на 2%».")
        dels = [Btn(text=f"🗑 {i}", callback_data=f"pf:al:del:{r['id']}") for i, r in enumerate(rows, 1)]
        return "\n".join(lines), kb(
            *[dels[i:i + 5] for i in range(0, len(dels), 5)],
            [Btn(text="➕ Новая тревога", callback_data="pf:al:new"),
             Btn(text="⚡ Стандартный набор", callback_data="pf:al:preset")],
            [Btn(text="⬅️ Рынки", callback_data="pf:back")],
        )

    @router.callback_query(F.data == "pf:al")
    async def alerts(call: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await edit(call, *await list_view(call.from_user.id))
        await call.answer()

    @router.message(Command("alerts"))
    async def alerts_cmd(message: Message, state: FSMContext) -> None:
        await state.clear()
        text, markup = await list_view(message.from_user.id)
        await message.answer(text, reply_markup=markup)

    @router.callback_query(F.data.startswith("pf:al:del:"))
    async def delete(call: CallbackQuery) -> None:
        await ctx.db.execute("UPDATE price_alerts SET active = 0 WHERE id = ? AND user_id = ?",
                             (int(call.data.rsplit(":", 1)[1]), call.from_user.id))
        await edit(call, *await list_view(call.from_user.id))
        await call.answer("Тревога удалена")

    @router.callback_query(F.data.startswith("pf:al:off:"))
    async def mute(call: CallbackQuery) -> None:
        """Кнопка под сработавшей тревогой."""
        await ctx.db.execute("UPDATE price_alerts SET active = 0 WHERE id = ? AND user_id = ?",
                             (int(call.data.rsplit(":", 1)[1]), call.from_user.id))
        try:
            await call.message.edit_reply_markup(reply_markup=None)
        except TelegramBadRequest:
            pass
        await call.answer("Тревога удалена")

    @router.callback_query(F.data == "pf:al:new")
    async def new(call: CallbackQuery) -> None:
        count = await ctx.db.fetchone(
            "SELECT COUNT(*) AS c FROM price_alerts WHERE user_id = ? AND active = 1", (call.from_user.id,))
        if count and count["c"] >= MAX_ALERTS:
            await call.answer(f"Можно не больше {MAX_ALERTS} тревог", show_alert=True)
            return
        buttons = [Btn(text=f"{i.icon} {i.name}", callback_data=f"pf:al:i:{n}") for n, i in enumerate(INSTRUMENTS)]
        if await has_ibkr(call.from_user.id):
            buttons.append(Btn(text="💼 Мой портфель", callback_data="pf:al:i:p"))
        await edit(call, "🔔 <b>Для чего тревога?</b>",
                   kb(*[buttons[i:i + 2] for i in range(0, len(buttons), 2)],
                      [Btn(text="⬅️ Назад", callback_data="pf:al")]))
        await call.answer()

    async def has_ibkr(user_id: int) -> bool:
        return await ctx.db.fetchone("SELECT 1 FROM ibkr_accounts WHERE user_id = ?", (user_id,)) is not None

    @router.callback_query(F.data == "pf:al:i:p")
    async def pick_portfolio(call: CallbackQuery) -> None:
        await edit(call, "🔔 <b>💼 Мой портфель</b> — когда сообщить?\n\n"
                         "<i>По доходности за день без учёта пополнений. Отчёт IBKR приходит раз в сутки, "
                         "поэтому тревога сработает утром следующего дня.</i>",
                   kb([Btn(text="📈 " + KINDS["up"], callback_data="pf:al:k:p:up"),
                       Btn(text="📉 " + KINDS["down"], callback_data="pf:al:k:p:down")],
                      [Btn(text="📊 Каждая позиция: рост или падение, %", callback_data="pf:al:k:p:move")],
                      [Btn(text="⬅️ Назад", callback_data="pf:al:new")]))
        await call.answer()

    @router.callback_query(F.data == "pf:al:preset")
    async def preset(call: CallbackQuery) -> None:
        uid = call.from_user.id
        wanted = list(PRESET) + ([PORTFOLIO_PRESET, POSITIONS_PRESET] if await has_ibkr(uid) else [])
        existing = {(r["symbol"], r["kind"], r["value"]) for r in await ctx.db.fetchall(
            "SELECT symbol, kind, value FROM price_alerts WHERE user_id = ? AND active = 1", (uid,))}
        count = len(existing)
        added = 0
        for symbol, kind, value in wanted:
            if (symbol, kind, value) in existing or count >= MAX_ALERTS:
                continue
            await ctx.db.execute(
                "INSERT INTO price_alerts(user_id, symbol, kind, value, created_at) VALUES(?, ?, ?, ?, ?)",
                (uid, symbol, kind, value, utcnow()))
            count += 1
            added += 1
        text, markup = await list_view(uid)
        await edit(call, (f"⚡ Добавлено тревог: {added}.\n\n" if added else "⚡ Набор уже включён.\n\n") + text, markup)
        await call.answer()

    @router.callback_query(F.data.startswith("pf:al:i:"))
    async def pick_kind(call: CallbackQuery) -> None:
        n = int(call.data.rsplit(":", 1)[1])
        if not 0 <= n < len(INSTRUMENTS):
            await call.answer()
            return
        inst = INSTRUMENTS[n]
        await edit(call, f"🔔 <b>{escape(inst.name)}</b> — когда сообщить?",
                   kb([Btn(text="⬆️ " + KINDS["above"], callback_data=f"pf:al:k:{n}:above"),
                       Btn(text="⬇️ " + KINDS["below"], callback_data=f"pf:al:k:{n}:below")],
                      [Btn(text="📈 " + KINDS["up"], callback_data=f"pf:al:k:{n}:up"),
                       Btn(text="📉 " + KINDS["down"], callback_data=f"pf:al:k:{n}:down")],
                      [Btn(text="⬅️ Назад", callback_data="pf:al:new")]))
        await call.answer()

    @router.callback_query(F.data.startswith("pf:al:k:"))
    async def ask_value(call: CallbackQuery, state: FSMContext) -> None:
        _, _, _, n, kind = call.data.split(":")
        if n == "p":
            await state.set_state(AlertSetup.value)
            await state.update_data(symbol=POSITIONS if kind == "move" else PORTFOLIO, kind=kind)
            title = "Каждая позиция: рост или падение за день, %" if kind == "move" else KINDS[kind]
            await edit(call, f"🔔 <b>💼 Мой портфель</b> · {title}\n\nНапишите процент, например <code>2</code>.",
                       kb([Btn(text="⬅️ Назад", callback_data="pf:al:i:p")]))
            await call.answer()
            return
        inst = INSTRUMENTS[int(n)]
        now = ""
        try:
            q = await market.quote(inst.symbol)
            unit = f" {escape(inst.unit)}" if inst.unit else ""
            now = f"\nСейчас: <b>{fmt(q.price)}</b>{unit}"
        except Exception:  # noqa: BLE001
            pass
        await state.set_state(AlertSetup.value)
        await state.update_data(symbol=inst.symbol, kind=kind)
        hint = "цену, например <code>40</code>" if kind in ("above", "below") else "процент, например <code>2</code>"
        await edit(call, f"🔔 <b>{escape(inst.name)}</b> · {KINDS[kind]}{now}\n\nНапишите {hint}.",
                   kb([Btn(text="⬅️ Назад", callback_data=f"pf:al:i:{n}")]))
        await call.answer()

    @router.message(AlertSetup.value, F.text, ~F.text.startswith("/"))
    async def got_value(message: Message, state: FSMContext) -> None:
        m = NUM_RE.match(message.text)
        value = float(m.group(1).replace(",", ".")) if m else 0
        if not value:
            await message.answer("Нужно число больше нуля, например <code>40</code> или <code>2,5</code>.")
            return
        data = await state.get_data()
        await state.clear()
        await ctx.db.execute(
            "INSERT INTO price_alerts(user_id, symbol, kind, value, created_at) VALUES(?, ?, ?, ?, ?)",
            (message.from_user.id, data["symbol"], data["kind"], value, utcnow()),
        )
        text, markup = await list_view(message.from_user.id)
        await message.answer("✅ Тревога сохранена.\n\n" + text, reply_markup=markup)

    # ---------- проверка ----------
    async def fire(r, text: str, day: str) -> None:
        one_shot = r["kind"] in ("above", "below")
        markup = None if one_shot else kb([Btn(text="🔕 Больше не напоминать", callback_data=f"pf:al:off:{r['id']}")])
        try:
            await ctx.bot.send_message(r["user_id"], text, reply_markup=markup)
        except TelegramForbiddenError:
            await ctx.db.execute("UPDATE price_alerts SET active = 0 WHERE id = ?", (r["id"],))
            return
        except Exception:  # noqa: BLE001
            log.exception("alert %s send failed", r["id"])
            return
        await ctx.db.execute(
            "UPDATE price_alerts SET last_fired = ?, active = ? WHERE id = ?", (day, 0 if one_shot else 1, r["id"]))

    async def check_portfolio(rows, now: float) -> None:
        load = ctx.state.get("markets.portfolio")
        if not load:
            return
        for uid in sorted({r["user_id"] for r in rows}):
            if now - last_portfolio_check.get(uid, -PORTFOLIO_EVERY) < PORTFOLIO_EVERY:
                continue
            last_portfolio_check[uid] = now
            pf = await load(uid)
            ret = getattr(pf, "day_return", None) if not isinstance(pf, Exception) else None
            if not ret or getattr(pf, "stale", False):
                continue
            day, pct = ret
            for r in rows:
                if r["user_id"] != uid or r["last_fired"] == day.isoformat():
                    continue
                hit = pct >= r["value"] if r["kind"] == "up" else pct <= -r["value"]
                if hit:
                    shown = f"{pct:+.2f}%".replace(".", ",")
                    text = (f"🔔 <b>Тревога</b>\n{describe(PORTFOLIO, r['kind'], r['value'])}\n\n"
                            f"Доходность за {day:%d.%m}: <b>{shown}</b>")
                    await fire(r, text, day.isoformat())

    async def check_positions(rows) -> None:
        """Каждая позиция портфеля: одно сообщение со всеми, кто сегодня сдвинулся больше порога."""
        load = ctx.state.get("markets.portfolio")
        if not load:
            return
        for r in rows:
            pf = await load(r["user_id"])
            positions = getattr(pf, "positions", None) if not isinstance(pf, Exception) else None
            if not positions:
                continue
            held = [p for p in positions if abs(p.value_base) >= MIN_POSITION_VALUE]
            symbols = [yahoo_symbol(p.symbol, p.currency) for p in held]
            quotes = await market.quotes(symbols)
            movers = []
            for p, ysym, q in zip(held, symbols, quotes):
                if isinstance(q, Exception) or q.day_pct is None or abs(q.day_pct) < r["value"]:
                    continue
                key = f"posalert:{r['user_id']}:{ysym}:{q.market_date.isoformat()}"
                if await ctx.db.get_kv(key):
                    continue
                await ctx.db.set_kv(key, "1")
                movers.append((p, q))
            if not movers:
                continue
            movers.sort(key=lambda m: m[1].day_pct)
            lines = [f"🔔 <b>Тревога: позиции портфеля</b> · за день больше ±{fmt(r['value'])}%", ""]
            for p, q in movers:
                icon = "🟢" if q.day_pct > 0 else "🔴"
                lines.append(f"{icon} <code>{escape(p.symbol):<5}</code> <b>{q.day_pct:+.2f}%</b>".replace(".", ",")
                             + f" · {fmt(q.price)} {escape(p.currency)}")
            lines.append("\n<i>Цены Yahoo Finance, задержка до 15 мин. Каждая бумага — не чаще раза в день.</i>")
            try:
                await ctx.bot.send_message(r["user_id"], "\n".join(lines),
                                           reply_markup=kb([Btn(text="🔕 Больше не напоминать",
                                                                callback_data=f"pf:al:off:{r['id']}")]))
            except TelegramForbiddenError:
                await ctx.db.execute("UPDATE price_alerts SET active = 0 WHERE id = ?", (r["id"],))
            except Exception:  # noqa: BLE001
                log.exception("positions alert %s send failed", r["id"])

    async def check(now: float | None = None) -> None:
        all_rows = await ctx.db.fetchall("SELECT * FROM price_alerts WHERE active = 1")
        port_rows = [r for r in all_rows if r["symbol"] == PORTFOLIO]
        if port_rows:
            await check_portfolio(port_rows, now if now is not None else time.monotonic())
        pos_rows = [r for r in all_rows if r["symbol"] == POSITIONS]
        if pos_rows:
            await check_positions(pos_rows)
        rows = [r for r in all_rows if r["symbol"] not in (PORTFOLIO, POSITIONS)]
        symbols = sorted({r["symbol"] for r in rows})
        if not symbols:
            return
        quotes = dict(zip(symbols, await market.quotes(symbols)))
        for r in rows:
            q = quotes.get(r["symbol"])
            if isinstance(q, Exception) or q is None or not triggered(r["kind"], r["value"], q):
                continue
            day = q.market_date.isoformat()
            if r["kind"] in ("up", "down") and r["last_fired"] == day:
                continue
            inst = BY_SYMBOL.get(r["symbol"])
            unit = f" {escape(inst.unit)}" if inst and inst.unit else ""
            move = (f" · за день {q.day_pct:+.2f}%".replace(".", ",") if q.day_pct is not None else "")
            text = f"🔔 <b>Тревога</b>\n{describe(r['symbol'], r['kind'], r['value'])}\n\nСейчас: <b>{fmt(q.price)}</b>{unit}{move}"
            await fire(r, text, day)

    async def run_forever() -> None:
        while True:
            try:
                await check()
            except Exception:  # noqa: BLE001
                log.exception("alerts check failed")
            await asyncio.sleep(CHECK_EVERY)

    ctx.background.append(run_forever)
    ctx.state["alerts.check"] = check
