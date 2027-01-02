"""Почерк: дела без общих счетов, сделанные почти одинаково.

Тот, кто гоняет деньги через разные счета, часто повторяет свои привычки: оставляет посреднику одну и ту же долю, ждёт столько же минут,
собирает деньги с одного и того же числа людей. Группы (groups.py) такие дела не свяжут: общих счетов в них нет.
На оценку риска почерк не влияет и ничего не доказывает: это совет посмотреть дела рядом.
"""
from __future__ import annotations  # чтобы запись «Style | None» понимал и Python 3.9
from dataclasses import dataclass
from statistics import median

import pandas as pd

from .cases import Case
from .rules import YOUNG_ACCOUNT_DAYS, plural

HIGH = 70
LINE, FAN = ("Цепочка посредников", "Кольцо"), ("Сбор и вывод",)   # здесь привычек видно сразу несколько
MIN_STEPS = 3      # по двум переводам привычку не увидеть
SAME_SHARE = 0.01  # доля, которую оставляют себе, отличается не больше чем на 1%
SAME_SPREAD = 0.03
SAME_TIME = 1.5    # и время отличается не больше чем в полтора раза


@dataclass
class Style:
    kind: str
    share: float     # какую долю денег оставил себе посредник
    spread: float    # насколько эта доля гуляет внутри дела
    minutes: float   # в цепочке пауза между переводами, в сборе сколько шёл сбор
    people: int      # сколько человек прислали деньги, в цепочке 0
    age: int         # возраст счёта, который вывел деньги, в цепочке 0 или 1: старые посредники или новые

    def like(self, other: Style) -> bool:
        slow, fast = max(self.minutes, other.minutes), min(self.minutes, other.minutes)
        return (self.kind == other.kind and abs(self.share - other.share) <= SAME_SHARE and abs(self.spread - other.spread) <= SAME_SPREAD
                and slow <= SAME_TIME * fast and abs(self.people - other.people) <= 1 and abs(self.age - other.age) <= (1 if self.people else 0))


def _minutes(span) -> float:
    return span.total_seconds() / 60


def style_of(rows: pd.DataFrame, case: Case) -> Style | None:
    """rows: операции дела по времени. None, если привычек не видно."""
    times, amounts = list(rows["timestamp"]), list(rows["amount"])
    if case.kind in LINE and len(rows) >= MIN_STEPS:
        kept = [1 - after / before for before, after in zip(amounts, amounts[1:])]
        ages = rows["sender_account_age_days"].iloc[1:]
        return Style(case.kind, median(kept), max(kept) - min(kept), median(_minutes(b - a) for a, b in zip(times, times[1:])), 0, int(ages.median() < YOUNG_ACCOUNT_DAYS))
    if case.kind in FAN:
        out = rows[rows["sender_account"].isin(rows["receiver_account"])]
        into = rows[~rows["transaction_id"].isin(out["transaction_id"])]
        ages = out["sender_account_age_days"].dropna()
        if len(out) and len(into) >= MIN_STEPS and len(ages):
            return Style(case.kind, 1 - out["amount"].sum() / into["amount"].sum(), 0, _minutes(into["timestamp"].max() - into["timestamp"].min()),
                         into["sender_account"].nunique(), int(ages.min()))
    return None


def _between(values, sign: str = "") -> str:
    low, high = round(min(values)), round(max(values))
    return f"{low}{sign}" if low == high else f"{low}–{high}{sign}"


def _words(styles: list[Style]) -> str:
    """Что у дел общего, простыми словами."""
    kept = _between([max(0, one.share) * 100 for one in styles], "%")
    if styles[0].kind in LINE:
        return f"Посредники каждый раз оставляют себе {kept} и отправляют деньги дальше через {_between([one.minutes for one in styles])} мин."
    hours, people = _between([one.minutes / 60 for one in styles]), {one.people for one in styles}
    return f"Деньги присылали {plural(people.pop(), 'человек', 'человека', 'человек') if len(people) == 1 else _between(people) + ' человек'} за {hours} ч, на счёте осталось {kept}, возраст счёта в днях: {_between([one.age for one in styles])}."


def find_alike(tx: pd.DataFrame, cases: list[Case]) -> dict[str, dict]:
    """{дело: {"cases": похожие на него дела, "words": что у них общего}}. Только красные дела, у которых нет общих счетов."""
    by_id, styles = tx.set_index("transaction_id", drop=False), {}
    for case in cases:
        if case.risk >= HIGH and case.kind in LINE + FAN:
            style = style_of(by_id.loc[case.tx_ids].sort_values("timestamp", kind="stable"), case)
            if style:
                styles[case.key] = (case, style)
    result = {}
    for key, (case, style) in styles.items():
        near = [(one, other) for name, (one, other) in styles.items() if name != key and style.like(other) and not set(one.accounts) & set(case.accounts)]
        if near:
            result[key] = {"cases": [one.key for one, _ in near], "words": _words([style, *(other for _, other in near)])}
    return result
