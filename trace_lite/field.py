"""Итог замера «вручную против Outflow» для главной страницы.

Таблицу скачивают на странице zamer.html и кладут в data/zamer.csv. Пока её нет или людей меньше трёх, на главной об этом ничего нет.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import csv
import io
from pathlib import Path
from statistics import median

FILE = Path(__file__).parent.parent / "data" / "zamer.csv"
ENOUGH = 3                       # столько людей нужно для итога, как и на странице замера
COUNTED = "в итоге"              # пробы команды и те, кто ушёл, в итог не входят
TOOLS = ("Excel", "Сайт")


def _total(tries: list[dict]) -> dict:
    """Кто нашёл не все цепочки, в медиане времени стоит после всех, кто нашёл все."""
    found, chains = [int(one["Найдено цепочек"]) for one in tries], [int(one["Всего цепочек"]) for one in tries]
    times = [int(one["Время, сек"]) if got == all_ else float("inf") for one, got, all_ in zip(tries, found, chains)]
    middle = median(times)
    return {"found": sum(found), "chains": sum(chains), "all": sum(a == b for a, b in zip(found, chains)),
            "seconds": round(middle) if middle != float("inf") else None}


def field_test(file: Path = FILE) -> dict | None:
    """Сколько цепочек нашли в Excel и на сайте. Числа только из таблицы, сами ничего не дописываем."""
    if not file.exists():
        return None
    raw = file.read_bytes()
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:   # таблицу пересохранили в русском Excel
        text = raw.decode("cp1251")
    rows = [row for row in csv.DictReader(io.StringIO(text), delimiter=";") if row["Учитывается"] == COUNTED]
    tries = {tool: [row for row in rows if row["Способ"] == tool] for tool in TOOLS}
    people = len(tries["Сайт"])
    if len(tries["Excel"]) != people:
        raise ValueError("В data/zamer.csv у каждого участника должно быть два задания: Excel и Сайт.")
    return {"people": people, "excel": _total(tries["Excel"]), "site": _total(tries["Сайт"])} if people >= ENOUGH else None
