from bot.core import sysinfo


def test_percentile():
    assert sysinfo.percentile([1, 2, 3, 4, 100], 95) == 100
    assert sysinfo.percentile([5.0], 95) == 5.0


async def test_report():
    mon = sysinfo.CpuMonitor()
    mon.samples.extend([1.0] * 59 + [30.0])
    text = await sysinfo.report(mon)
    assert text.startswith("🖥 <b>Сервер</b>") and "Процессор сейчас" in text
    assert "Средняя за последний час: 1,5%" in text and "95-й процентиль" in text
    assert "за 1 ч: 1,5%" in text and "<1" not in text
    assert "Память:" in text and "Диск:" in text and "Сам бот:" in text
