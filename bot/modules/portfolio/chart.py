"""Рисование графиков (matplotlib ставится на сервере в фоне при первом запуске)."""
from __future__ import annotations

import asyncio
import io
import logging
import os
import subprocess
import sys
from datetime import date

log = logging.getLogger(__name__)

REQUIREMENTS = os.path.join(os.path.dirname(__file__), "..", "..", "..", "requirements-charts.txt")
COLORS = {"Мой портфель": "#2563eb", "S&P 500": "#f97316", "Nasdaq-100": "#16a34a"}
_install: asyncio.Task | None = None


def available() -> bool:
    import importlib
    importlib.invalidate_caches()  # библиотеку могли поставить уже после запуска бота
    try:
        import matplotlib  # noqa: F401
    except ImportError:
        return False
    return True


async def ensure_installed() -> bool:
    """Поставить matplotlib в фоне (не задерживая запуск бота). True — можно рисовать."""
    global _install
    if available():
        return True
    if _install is None or _install.done():
        _install = asyncio.create_task(asyncio.to_thread(_pip_install))
    return False


def _pip_install() -> None:
    path = os.path.abspath(REQUIREMENTS)
    try:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "-r", path],
                       check=True, timeout=1800, capture_output=True)
        log.info("chart libraries installed")
    except Exception:  # noqa: BLE001
        log.exception("chart libraries install failed")


def render(series: dict[str, list[tuple[date, float]]], title: str) -> bytes:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.dates as mdates
    import matplotlib.pyplot as plt
    from matplotlib.ticker import FuncFormatter

    fig, ax = plt.subplots(figsize=(8, 4.5), dpi=150)
    for name, points in series.items():
        if not points:
            continue
        xs, ys = zip(*points)
        last = ys[-1]
        ax.plot(xs, ys, label=f"{name}  {last:+.1f}%".replace(".", ","),
                color=COLORS.get(name), linewidth=2.4 if "портфель" in name else 1.6)
    ax.axhline(0, color="#9ca3af", linewidth=0.8)
    ax.set_title(title, fontsize=13, loc="left")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:+.0f}%"))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    ax.grid(alpha=0.25)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    ax.legend(loc="upper left", frameon=False, fontsize=10)
    fig.autofmt_xdate()
    fig.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()
