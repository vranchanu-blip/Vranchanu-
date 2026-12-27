"""Модуль «Сводки»: утренний брифинг и вечерние итоги биржи США."""
from __future__ import annotations

import asyncio
import logging
import re
from datetime import datetime, time, timedelta, timezone
from html import escape
from zoneinfo import ZoneInfo

from aiogram import F, Router
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton as Btn, InlineKeyboardMarkup, Message

from bot.core.registry import AppContext, Module
from bot.core.usertz import user_zone

log = logging.getLogger(__name__)

NY = ZoneInfo("America/New_York")
EVENING_AT = time(16, 30)               # после закрытия биржи США (16:00) и задержки котировок
MORNING_WINDOW = timedelta(hours=2)     # если бот был выключен в нужное время — догоняем
EVENING_WINDOW = timedelta(hours=3)
DEFAULT_MORNING = "07:30"
MORNING_TIMES = ["06:00", "06:30", "07:00", "07:30", "08:00", "08:30", "09:00", "09:30"]
TIME_RE = re.compile(r"^\s*([01]?\d|2[0-3])[:.\s]([0-5]\d)\s*$")
WEEKDAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]


class BriefingTime(StatesGroup):
    time = State()


def kb(*rows: list[Btn]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[r for r in rows if r])


def setup(ctx: AppContext) -> Module:
    router = Router(name="briefing")

    async def settings(user_id: int):
        await ctx.db.execute(
            "INSERT OR IGNORE INTO briefing(user_id, morning_time, evening, etf) VALUES(?, ?, 1, 1)",
            (user_id, DEFAULT_MORNING),
        )
        return await ctx.db.fetchone("SELECT * FROM briefing WHERE user_id = ?", (user_id,))

    async def enable_defaults() -> None:
        """Один раз: включить сводки всем, у кого они были выключены (раньше по умолчанию всё было выкл)."""
        if await ctx.db.get_kv("briefing_defaults_v1"):
            return
        users = await ctx.db.fetchall("SELECT id FROM users")
        for u in users:
            await settings(u["id"])
        await ctx.db.execute(
            "UPDATE briefing SET morning_time = ?, evening = 1, etf = 1 "
            "WHERE morning_time IS NULL AND evening = 0 AND etf = 0",
            (DEFAULT_MORNING,),
        )
        await ctx.db.set_kv("briefing_defaults_v1", "1")

    async def update(user_id: int, **fields) -> None:
        await settings(user_id)
        cols = ", ".join(f"{k} = ?" for k in fields)
        await ctx.db.execute(f"UPDATE briefing SET {cols} WHERE user_id = ?", (*fields.values(), user_id))

    # ---------- содержимое ----------
    async def safe(coro, what: str):
        try:
            return await coro
        except Exception as exc:  # noqa: BLE001
            log.warning("briefing %s failed: %r", what, exc)
            return None

    async def morning_text(user_id: int, now_utc: datetime | None = None) -> str:
        tz = await user_zone(ctx.db, user_id)
        now = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
        weather_fn = ctx.state.get("weather.short")
        snap_fn = ctx.state.get("markets.snapshot")
        fx_fn = ctx.state.get("fx.latest")
        weather, snap, fx = await asyncio.gather(
            safe(weather_fn(user_id), "weather") if weather_fn else asyncio.sleep(0),
            safe(snap_fn(user_id), "markets") if snap_fn else asyncio.sleep(0),
            safe(fx_fn(), "fx") if fx_fn else asyncio.sleep(0),
        )
        lines = [f"☀️ <b>Доброе утро!</b> {WEEKDAYS[now.weekday()].capitalize()}, {now:%d.%m}", ""]
        lines += [weather, ""] if weather else ["🌤 Погода: добавьте место в «🌤 Погода», чтобы видеть её здесь.", ""]
        if snap:
            quotes, pf = snap
            lines += ["📈 <b>Рынки</b> <i>(за последнюю сессию)</i>", *ctx.state["markets.lines"](quotes, pf), ""]
        if fx:
            lines += [f"💱 <b>Курсы {'НБР' if fx.source == 'BNR' else 'ЕЦБ'}</b>", *ctx.state["fx.lines"](fx, compact=True), ""]
        lines += await today_reminders(user_id, tz, now)
        return "\n".join(lines).rstrip()

    async def today_reminders(user_id: int, tz: ZoneInfo, now: datetime) -> list[str]:
        rows = await ctx.db.fetchall(
            "SELECT text, due_at FROM reminders WHERE user_id = ? AND active = 1 ORDER BY due_at", (user_id,)
        )
        today = [(datetime.fromisoformat(r["due_at"]).astimezone(tz), r["text"]) for r in rows]
        today = [(d, t) for d, t in today if d.date() == now.date()]
        if not today:
            return ["📝 На сегодня напоминаний нет."]
        out = ["📝 <b>Сегодня</b>"] + [f"• {d:%H:%M} — {escape(t)}" for d, t in today[:7]]
        if len(today) > 7:
            out.append(f"…и ещё {len(today) - 7}")
        return out

    async def evening_text(user_id: int, ny_today=None) -> str | None:
        """None — сегодня торгов не было (выходной или праздник)."""
        snap_fn = ctx.state.get("markets.snapshot")
        snap = await safe(snap_fn(user_id), "markets") if snap_fn else None
        if not snap:
            return "⚠️ Не удалось получить котировки для вечерней сводки."
        quotes, pf = snap
        spx = quotes.get("^GSPC")
        ny_today = ny_today or datetime.now(NY).date()
        if getattr(spx, "market_date", None) != ny_today:
            return None
        lines = [f"🌙 <b>Итоги дня на бирже США</b> · {ny_today:%d.%m}", "",
                 *ctx.state["markets.lines"](quotes, pf), ""]
        if pf is not None:
            lines.append("<i>Портфель — по последнему отчёту IBKR; за сегодня он появится завтра утром.</i>")
        return "\n".join(lines).rstrip()

    # ---------- экран ----------
    def evening_local(tz: ZoneInfo) -> str:
        today = datetime.now(NY).date()
        return datetime.combine(today, EVENING_AT, NY).astimezone(tz).strftime("%H:%M")

    async def view(user_id: int) -> tuple[str, InlineKeyboardMarkup]:
        s = await settings(user_id)
        tz = await user_zone(ctx.db, user_id)
        morning = s["morning_time"]
        text = (
            "☀️ <b>Сводки</b>\n\n"
            f"☀️ <b>Утренний брифинг:</b> {'каждый день в ' + morning if morning else 'выключен'}\n"
            "<i>Погода, рынки и ваш портфель, курсы НБР и напоминания на день — одним сообщением.</i>\n\n"
            f"🌙 <b>Вечерние итоги биржи:</b> {'по будням в ' + evening_local(tz) if s['evening'] else 'выключены'}\n"
            "<i>Как закрылись индексы, сырьё, крипта и ваш портфель — сразу после закрытия биржи США.</i>\n\n"
            f"🔍 <b>Обзор ETF:</b> {'по будням в ' + evening_local(tz) if s['etf'] else 'выключен'}\n"
            "<i>Лидеры и самые слабые за день и неделю, фонды в сильном тренде и сильно подешевевшие — "
            "из 34 популярных ETF.</i>"
        )
        return text, kb(
            [Btn(text=f"☀️ Утро: {morning or 'выкл'}", callback_data="br:mt"),
             Btn(text=f"🌙 Вечер: {'вкл' if s['evening'] else 'выкл'}", callback_data="br:ev")],
            [Btn(text=f"🔍 ETF: {'вкл' if s['etf'] else 'выкл'}", callback_data="br:etf")],
            [Btn(text="👀 Утренний сейчас", callback_data="br:now:m"),
             Btn(text="👀 Вечерний сейчас", callback_data="br:now:e")],
            [Btn(text="🏠 Главное меню", callback_data="core:main")],
        )

    async def edit(call: CallbackQuery, text: str, markup: InlineKeyboardMarkup) -> None:
        try:
            await call.message.edit_text(text, reply_markup=markup)
        except TelegramBadRequest as exc:
            if "not modified" not in str(exc):
                raise

    @router.callback_query(F.data.in_({"m:briefing", "br:home"}))
    async def home(call: CallbackQuery, state: FSMContext) -> None:
        await state.clear()
        await edit(call, *await view(call.from_user.id))
        await call.answer()

    @router.message(Command("briefing"))
    async def briefing_cmd(message: Message, state: FSMContext) -> None:
        await state.clear()
        text, markup = await view(message.from_user.id)
        await message.answer(text, reply_markup=markup)

    @router.callback_query(F.data == "br:ev")
    async def toggle_evening(call: CallbackQuery) -> None:
        s = await settings(call.from_user.id)
        await update(call.from_user.id, evening=0 if s["evening"] else 1)
        await edit(call, *await view(call.from_user.id))
        await call.answer("Вечерние итоги включены" if not s["evening"] else "Вечерние итоги выключены")

    @router.callback_query(F.data == "br:etf")
    async def toggle_etf(call: CallbackQuery) -> None:
        s = await settings(call.from_user.id)
        await update(call.from_user.id, etf=0 if s["etf"] else 1)
        await edit(call, *await view(call.from_user.id))
        await call.answer("Обзор ETF включён" if not s["etf"] else "Обзор ETF выключен")

    @router.callback_query(F.data == "br:mt")
    async def pick_time(call: CallbackQuery) -> None:
        times = [Btn(text=t, callback_data=f"br:t:{t.replace(':', '')}") for t in MORNING_TIMES]
        await edit(call, "☀️ <b>Во сколько присылать утренний брифинг?</b>",
                   kb(times[:4], times[4:],
                      [Btn(text="⌨️ Своё время", callback_data="br:t:custom"),
                       Btn(text="🔕 Выключить", callback_data="br:t:off")],
                      [Btn(text="⬅️ Назад", callback_data="br:home")]))
        await call.answer()

    @router.callback_query(F.data.startswith("br:t:"))
    async def set_time(call: CallbackQuery, state: FSMContext) -> None:
        value = call.data.rsplit(":", 1)[1]
        if value == "custom":
            await state.set_state(BriefingTime.time)
            await edit(call, "⌨️ Напишите время в формате <code>ЧЧ:ММ</code>, например <code>07:15</code>.",
                       kb([Btn(text="⬅️ Назад", callback_data="br:mt")]))
            await call.answer()
            return
        hhmm = None if value == "off" else f"{value[:2]}:{value[2:]}"
        await update(call.from_user.id, morning_time=hhmm, morning_sent=None)
        await edit(call, *await view(call.from_user.id))
        await call.answer(f"Буду присылать в {hhmm}" if hhmm else "Утренний брифинг выключен")

    @router.message(BriefingTime.time, F.text, ~F.text.startswith("/"))
    async def set_time_text(message: Message, state: FSMContext) -> None:
        m = TIME_RE.match(message.text)
        if not m:
            await message.answer("Не понял время. Пример: <code>07:15</code>")
            return
        await state.clear()
        await update(message.from_user.id, morning_time=f"{int(m.group(1)):02d}:{m.group(2)}", morning_sent=None)
        text, markup = await view(message.from_user.id)
        await message.answer(text, reply_markup=markup)

    @router.callback_query(F.data.startswith("br:now:"))
    async def show_now(call: CallbackQuery) -> None:
        await call.answer("Собираю…")
        if call.data.endswith(":m"):
            text = await morning_text(call.from_user.id)
        else:
            text = await evening_text(call.from_user.id) or \
                "🌙 Сегодня биржа США не работала (выходной или праздник) — итогов нет."
        await call.message.answer(text, disable_web_page_preview=True)

    # ---------- расписание ----------
    async def send(user_id: int, text: str) -> bool:
        try:
            await ctx.bot.send_message(user_id, text, disable_web_page_preview=True)
            return True
        except TelegramForbiddenError:
            await update(user_id, morning_time=None, evening=0)
        except Exception:  # noqa: BLE001
            log.exception("briefing send to %s failed", user_id)
        return False

    async def tick(now_utc: datetime) -> None:
        rows = await ctx.db.fetchall(
            "SELECT * FROM briefing WHERE morning_time IS NOT NULL OR evening = 1 OR etf = 1"
        )
        ny = now_utc.astimezone(NY)
        for r in rows:
            uid = r["user_id"]
            if r["morning_time"]:
                local = now_utc.astimezone(await user_zone(ctx.db, uid))
                today = local.date().isoformat()
                hh, mm = map(int, r["morning_time"].split(":"))
                target = local.replace(hour=hh, minute=mm, second=0, microsecond=0)
                if r["morning_sent"] != today and target <= local < target + MORNING_WINDOW:
                    await update(uid, morning_sent=today)
                    await send(uid, await morning_text(uid, now_utc))
            if (r["evening"] or r["etf"]) and ny.weekday() < 5 and r["evening_sent"] != ny.date().isoformat():
                target = datetime.combine(ny.date(), EVENING_AT, NY)
                if target <= ny < target + EVENING_WINDOW:
                    await update(uid, evening_sent=ny.date().isoformat())
                    text = await evening_text(uid, ny.date())
                    if text is None:  # праздник, торгов не было
                        continue
                    if r["evening"]:
                        await send(uid, text)
                    etf_fn = ctx.state.get("etf.text")
                    if r["etf"] and etf_fn:
                        etf = await safe(etf_fn(uid), "etf")
                        if etf:
                            await send(uid, etf)

    async def run_forever() -> None:
        await enable_defaults()
        while True:
            try:
                await tick(datetime.now(timezone.utc))
            except Exception:  # noqa: BLE001
                log.exception("briefing loop failed")
            await asyncio.sleep(60)

    ctx.background.append(run_forever)
    ctx.state["briefing.tick"] = tick
    ctx.state["briefing.enable_defaults"] = enable_defaults
    return Module(key="briefing", title="☀️ Сводки", router=router)
