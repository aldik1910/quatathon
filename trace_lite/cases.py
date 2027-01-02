"""Дела: операции одной схемы собираем вместе, чтобы аналитик разбирал их как одну историю."""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
from dataclasses import dataclass
from datetime import datetime

import pandas as pd

from .rules import duration, money, plural
from .scoring import Analysis

STATUSES = ["Новое", "В работе", "Закрыто"]
NEED_PAPERS = "Нужны документы"                              # с таким выводом дело ещё в работе
OUTCOMES = ["Подозрительно", "Всё в порядке", NEED_PAPERS]  # вывод аналитика по делу
MAX_WHO = 60                                                # длина имени сотрудника
MAX_HISTORY = 50                                            # столько последних изменений вывода попадает в отчёт


@dataclass
class Case:
    key: str
    kind: str
    risk: int
    amount: float
    accounts: list[str]
    tx_ids: list[str]
    start: pd.Timestamp
    end: pd.Timestamp
    story: str
    scheme_index: int | None  # номер схемы на графе, у одиночной операции его нет


def known_history(sent) -> list[tuple[datetime, str, str, str]]:
    """Когда и кто ставил и менял вывод. Страница присылает это сама, поэтому чужие слова и непонятное время отбрасываем."""
    result = []
    for one in sent[-MAX_HISTORY:] if isinstance(sent, list) else []:
        before, after = (one.get("before") or "", one.get("after") or "") if isinstance(one, dict) else ("", "")
        try:
            when = datetime.strptime(one["at"], "%Y-%m-%dT%H:%M")
        except (KeyError, TypeError, ValueError):
            continue
        if before != after and all(name == "" or name in OUTCOMES for name in (before, after)):
            who = one.get("who")
            result.append((when, before, after, " ".join(who.split())[:MAX_WHO] if isinstance(who, str) else ""))
    return result


def history_line(before: str, after: str) -> str:
    """Та же фраза, что и на странице дела, см. historyLine в web/app.js."""
    if not before:
        return f"Поставлен вывод «{after}»"
    return f"Вывод изменён: был «{before}», стал «{after}»" if after else f"Вывод «{before}» отменён"


def decision_text(status: str, outcome: str) -> str:
    """Чем закончилась проверка дела, для общего отчёта."""
    if outcome:
        return outcome
    return {"Закрыто": "Закрыто без вывода", "В работе": "В работе"}.get(status, "Не разобрано")


def _story(kind: str, rows: pd.DataFrame, accounts: list[str]) -> tuple[str, float]:
    """Что произошло, одним-двумя предложениями, и главная сумма дела."""
    first, last = rows.iloc[0], rows.iloc[-1]
    spent, total = duration(first.timestamp, last.timestamp), rows["amount"].sum()
    count = plural(len(rows), "перевод", "перевода", "переводов")
    if kind == "Цепочка посредников":
        middle = plural(len(rows) - 1, "счёт", "счёта", "счетов")
        return (f"{first.sender_account} отправил {money(first.amount)}. Деньги прошли через {middle} "
                f"и за {spent} дошли до {last.receiver_account}: {money(last.amount)}."), first.amount
    if kind == "Кольцо":
        return (f"{first.sender_account} отправил {money(first.amount)}, и за {spent} к нему вернулось "
                f"{money(last.amount)}. По пути деньги прошли через "
                f"{plural(len(rows) - 1, 'счёт', 'счёта', 'счетов')}."), first.amount
    if kind == "Разделили и собрали":
        collected = rows.loc[rows["receiver_account"] == accounts[-1], "amount"].sum()
        return (f"{first.sender_account} отправил {money(first.amount)}. Сумму разделили на части, и за {spent} "
                f"{money(collected)} снова собрались на {accounts[-1]}."), first.amount
    if kind == "Сбор и вывод":
        people = rows["sender_account"].nunique() - 1
        out = rows[rows["sender_account"] == last.sender_account]
        if len(out) > 1:
            return (f"{plural(people, 'человек прислал', 'человека прислали', 'человек прислали')} деньги на "
                    f"{last.sender_account}. Потом {money(out['amount'].sum())} ушли частями: "
                    f"{plural(len(out), 'перевод', 'перевода', 'переводов')}."), out["amount"].sum()
        return (f"{plural(people, 'человек прислал', 'человека прислали', 'человек прислали')} деньги на "
                f"{last.sender_account}. Потом {money(last.amount)} ушли одним переводом "
                f"на {last.receiver_account}."), last.amount
    if kind == "Ночная серия":
        return (f"{first.sender_account} ночью за {spent} сделал {count} разным людям, "
                f"всего {money(total)}. Возможно, счётом управляет кто-то другой."), total
    if kind == "Сеть посредников":
        given = rows[rows["receiver_account"] == accounts[0]]
        out = rows[rows["sender_account"] == accounts[0]]
        story = (f"{plural(given['sender_account'].nunique(), 'счёт', 'счёта', 'счетов')} за {spent} передали на {accounts[0]} {money(given['amount'].sum())}. "
                 "Каждый сначала получал деньги от других людей и за сутки отправлял почти всё туда же.")
        return story + (f" Потом {money(out['amount'].sum())} ушли дальше: {plural(len(out), 'перевод', 'перевода', 'переводов')}." if len(out) else ""), given["amount"].sum()
    if kind == "Накопил и вывел":
        came, out = rows[rows["receiver_account"] == accounts[0]], rows[rows["sender_account"] == accounts[0]]
        return (f"{accounts[1]} прислал на {accounts[0]} {plural(len(came), 'похожую сумму', 'похожие суммы', 'похожих сумм')}, всего {money(came['amount'].sum())}. "
                f"Потом {money(out['amount'].sum())} ушли крупными частями: {plural(len(out), 'перевод', 'перевода', 'переводов')}."), came["amount"].sum()
    people = rows["receiver_account"].nunique()
    if kind == "Раздача":
        return (f"{first.sender_account} за {spent} сделал {count} новым получателям, всего {money(total)}. "
                "Каждая сумма намного выше обычной для этого счёта."), total
    if people > 1:
        return (f"{first.sender_account} сделал {count} разным людям за {spent}, всего {money(total)}. Каждая сумма чуть "
                "ниже круглого порога и намного выше обычной для этого счёта."), total
    return (f"{first.sender_account} сделал {count} на {first.receiver_account} за {spent}, всего {money(total)}. "
            "Каждая сумма чуть ниже круглого порога."), total


def build_cases(analysis: Analysis) -> list[Case]:
    """Одна схема - одно дело. Высокий риск вне схем становится отдельным делом.

    Крупная сумма обычному человеку это средний риск, но дело о ней тоже есть, в конце списка: решает аналитик.
    """
    by_id = analysis.transactions.set_index("transaction_id", drop=False)
    cases, used = [], set()
    for index, scheme in enumerate(analysis.schemes):
        rows = by_id.loc[scheme.tx_ids].sort_values("timestamp", kind="stable")
        story, amount = _story(scheme.kind, rows, scheme.accounts)
        if scheme.note:
            story += f" {scheme.note}"
        used.update(scheme.tx_ids)
        # В «Сборе» главный счёт тот, где собрали деньги, а не первый из отправителей
        first = [rows.iloc[-1]["sender_account"]] if scheme.kind == "Сбор и вывод" else []
        cases.append(Case(
            f"{scheme.kind}-{rows.index[0]}", scheme.kind, int(rows["risk_score"].max()), amount,
            list(dict.fromkeys(first + scheme.accounts)), list(rows.index),
            rows["timestamp"].min(), rows["timestamp"].max(), story, index))
    for row in by_id[((by_id["risk_score"] >= 70) | by_id.index.isin(analysis.doubts)) & ~by_id.index.isin(used)].itertuples(index=False):
        kind = "Карта в двух городах" if row.reasons[0].startswith("Карта:") else "Необычная сумма"
        cases.append(Case(
            f"Операция-{row.transaction_id}", kind, row.risk_score, row.amount,
            [row.sender_account, row.receiver_account], [row.transaction_id], row.timestamp, row.timestamp,
            f"{row.sender_account} отправил {money(row.amount)} на {row.receiver_account}. {row.reasons[0]}.", None))
    return sorted(cases, key=lambda c: (-c.risk, -c.amount))
