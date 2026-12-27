"""Нагрузка сервера для /admin: процессор, память, диск. Только Linux (/proc), без сторонних библиотек."""
from __future__ import annotations

import asyncio
import os
import shutil
from collections import deque

SAMPLE_EVERY = 60                  # раз в минуту
HISTORY = 24 * 60                  # сутки замеров


def _cpu_times() -> tuple[int, int] | None:
    """(занято, всего) в тиках с момента загрузки."""
    try:
        with open("/proc/stat") as f:
            parts = [int(x) for x in f.readline().split()[1:]]
    except (OSError, ValueError):
        return None
    idle = parts[3] + (parts[4] if len(parts) > 4 else 0)   # idle + iowait
    total = sum(parts[:8])                                  # без guest — он уже входит в user
    return total - idle, total


def _meminfo() -> dict[str, int]:
    out = {}
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                key, _, rest = line.partition(":")
                out[key] = int(rest.split()[0]) * 1024
    except (OSError, ValueError, IndexError):
        pass
    return out


def _rss() -> int | None:
    try:
        with open("/proc/self/status") as f:
            for line in f:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) * 1024
    except (OSError, ValueError):
        pass
    return None


def _uptime() -> float | None:
    try:
        with open("/proc/uptime") as f:
            return float(f.read().split()[0])
    except (OSError, ValueError):
        return None


def percentile(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, max(0, round(p / 100 * (len(s) - 1))))]


class CpuMonitor:
    def __init__(self) -> None:
        self.samples: deque[float] = deque(maxlen=HISTORY)   # % загрузки по минутам
        self._last = _cpu_times()

    def sample(self) -> float | None:
        now = _cpu_times()
        if not now or not self._last or now[1] == self._last[1]:
            self._last = now
            return None
        busy = (now[0] - self._last[0]) / (now[1] - self._last[1]) * 100
        self._last = now
        self.samples.append(busy)
        return busy

    async def run_forever(self) -> None:
        while True:
            await asyncio.sleep(SAMPLE_EVERY)
            self.sample()

    async def current(self) -> float | None:
        """Загрузка за последнюю секунду."""
        a = _cpu_times()
        await asyncio.sleep(1)
        b = _cpu_times()
        if not a or not b or b[1] == a[1]:
            return None
        return (b[0] - a[0]) / (b[1] - a[1]) * 100


def gb(n: float) -> str:
    return f"{n / 1024 ** 3:.1f}".replace(".", ",") + " ГБ"


def mb(n: float) -> str:
    return f"{n / 1024 ** 2:.0f} МБ"


def pct(v: float) -> str:
    return f"{v:.1f}%".replace(".", ",")


def duration(seconds: float) -> str:
    days, rest = divmod(int(seconds), 86400)
    hours, rest = divmod(rest, 3600)
    return f"{days} д {hours} ч" if days else f"{hours} ч {rest // 60} мин"


async def report(cpu: CpuMonitor) -> str:
    lines = ["🖥 <b>Сервер</b>"]
    now = await cpu.current()
    samples = list(cpu.samples)
    if now is not None:
        lines.append(f"Процессор сейчас: <b>{pct(now)}</b>")
    if samples:
        hour = samples[-60:]
        span = f"{len(samples) // 60} ч" if len(samples) >= 60 else f"{len(samples)} мин"
        lines.append(f"Средняя за последний час: {pct(sum(hour) / len(hour))} · за {span}: "
                     f"{pct(sum(samples) / len(samples))}")
        lines.append(f"95-й процентиль за то же время: {pct(percentile(samples, 95))} "
                     "<i>(Oracle смотрит на него за неделю, порог простоя ~20%)</i>")
    else:
        lines.append("<i>Статистика за час появится через несколько минут после запуска.</i>")
    try:
        la = os.getloadavg()
        lines.append(f"Load average: {la[0]:.2f} · {la[1]:.2f} · {la[2]:.2f} (ядер: {os.cpu_count()})")
    except OSError:
        pass
    mem = _meminfo()
    if mem.get("MemTotal"):
        used = mem["MemTotal"] - mem.get("MemAvailable", mem.get("MemFree", 0))
        lines.append(f"Память: {mb(used)} из {mb(mem['MemTotal'])} ({pct(used / mem['MemTotal'] * 100)})")
        if mem.get("SwapTotal"):
            swap = mem["SwapTotal"] - mem.get("SwapFree", 0)
            lines.append(f"Подкачка: {mb(swap)} из {mb(mem['SwapTotal'])}")
    rss = _rss()
    if rss:
        lines.append(f"Сам бот: {mb(rss)} памяти")
    try:
        du = shutil.disk_usage("/")
        lines.append(f"Диск: {gb(du.used)} из {gb(du.total)} ({pct(du.used / du.total * 100)})")
    except OSError:
        pass
    up = _uptime()
    if up:
        lines.append(f"Сервер работает: {duration(up)}")
    return "\n".join(lines)


MONITOR = CpuMonitor()
