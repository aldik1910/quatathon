"""Колонки чужого файла. Выгрузка банка называет их по-своему, поэтому человек один раз показывает, где что лежит.

Сами мы только подсказываем: неверная догадка испортила бы все оценки, и подтверждает её всегда человек.
Его выбор лежит первой строкой перед файлом, поэтому один и тот же файл с одним выбором всегда открывается одинаково.
"""
from __future__ import annotations  # чтобы запись «dict | None» понимал и Python 3.9
import json
import re

import pandas as pd

MARK = b"#outflow-columns:"
NEEDED = ("timestamp", "sender_account", "receiver_account", "amount")
OPTIONAL = ("time", "transaction_id", "channel", "city", "sender_account_age_days")
MAX_COLUMNS = 60
ACCOUNT = r"сч[её]т|iban|account|acc\b|шот"
# Порядок важен: «Возраст счёта отправителя» должен достаться возрасту, а не отправителю. Поле: что ищем и чего быть не должно
SIGNS = [
    ("sender_account_age_days", r"возраст|\bage\b|age days", r""),
    ("city", r"город|\bcity\b|қала", r""),
    ("channel", r"канал|channel|способ|арна", r""),
    ("sender_account", r"отправит|плательщ|списан|sender|payer|\bfrom\b|debit|дебет|жіберуші", r"имя|фио|наимен|name|банк|bank|иин|бин|бик|bic|дата|сумм|amount"),
    ("receiver_account", r"получат|зачислен|бенефиц|receiver|recipient|beneficiary|\bto\b|credit|кредит|алушы", r"имя|фио|наимен|name|банк|bank|иин|бин|бик|bic|дата|сумм|amount"),
    ("amount", r"сумм|amount|\bsum\b|сома", r"комис|fee|остат|balance|налог|валют"),
    ("time", r"время|\btime\b|уақыт", r"дата|date|күн"),
    ("timestamp", r"дата|date|timestamp|күн", r"открыт|рожд|birth|open"),
    ("transaction_id", r"\bid\b|номер|reference|референс|№|нөмір", ACCOUNT + r"|телефон|phone|карт"),
]


def split_choice(content: bytes) -> tuple[bytes, dict | None]:
    """Отделяет выбор человека от самого файла."""
    if not content.startswith(MARK):
        return content, None
    line, _, rest = content.partition(b"\n")
    try:
        choice = json.loads(line[len(MARK):])
    except ValueError:
        return rest, {}
    return rest, choice if isinstance(choice, dict) else {}


def guess(names: list[str]) -> dict:
    """Что на что похоже по названию: {поле: номер колонки}."""
    plain, found = [re.sub(r"[_\-./()]+", " ", name.lower()) for name in names], {}
    for field, wanted, wrong in SIGNS:
        fits = [i for i, name in enumerate(plain) if i not in found.values() and re.search(wanted, name) and not (wrong and re.search(wrong, name))]
        if fits:   # «Счёт отправителя» лучше, чем просто «Отправитель»
            found[field] = next((i for i in fits if re.search(ACCOUNT, plain[i])), fits[0]) if field.endswith("_account") else fits[0]
    return found


def describe(raw: pd.DataFrame) -> dict:
    """Названия колонок, по одному примеру из файла и наша догадка."""
    names = [str(name) for name in raw.columns]
    examples = [next((value.strip() for value in raw.iloc[:50, i].fillna("").astype(str) if value.strip()), "") for i in range(len(names))]
    return {"columns": [{"name": name[:80], "example": example[:60]} for name, example in zip(names, examples)], "guess": guess(names)}


def rename(raw: pd.DataFrame, choice: dict) -> pd.DataFrame:
    """Таблица с нашими названиями. Необязательных колонок может не быть, тогда они пустые."""
    def column(field):
        place = choice.get(field)
        return raw.iloc[:, place].fillna("").astype(str).str.strip() if place is not None else pd.Series("", index=raw.index)

    table = pd.DataFrame({field: column(field) for field in (*NEEDED, *OPTIONAL) if field != "time"})
    if choice.get("time") is not None:   # Excel дописывает к дате 0:00:00, настоящее время берём из своей колонки
        day, clock = table["timestamp"].str.split().str[0].fillna(""), column("time").str.replace(r"^(\d):", r"0\1:", regex=True)
        table["timestamp"] = (day + " " + clock).where(day.ne("") & clock.ne(""), "")
    if choice.get("transaction_id") is None:
        table["transaction_id"] = [f"N{i}" for i in range(1, len(table) + 1)]
    return table


def mistake(raw: pd.DataFrame, choice: dict) -> str:
    """Что не так с выбором. Пустая строка, если всё хорошо."""
    places = [choice.get(field) for field in (*NEEDED, *OPTIONAL) if choice.get(field) is not None]
    if any(type(place) is not int or not 0 <= place < raw.shape[1] for place in places):
        return "Такой колонки в файле нет. Выберите колонки ещё раз."
    if any(choice.get(field) is None for field in NEEDED):
        return "Выберите колонки для даты, отправителя, получателя и суммы."
    if len(set(places)) < len(places):
        return "Одна колонка выбрана дважды. Для каждой строки нужна своя."
    return ""
