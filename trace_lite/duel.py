"""Дуэль: человек собирает схему перевода денег, а настоящие правила пробуют её поймать.

Так видны слепые зоны правил: где схема проходит незамеченной и какой порог её пропустил.
Операции дуэли живут только внутри запроса: открытый файл, его оценки и results.csv не меняются.
"""
from dataclasses import dataclass
from datetime import timedelta

import pandas as pd

from .graph import build_graph, describe, layout_flow, money_steps
from .loader import REQUIRED
from .rules import run_rules, very_big_amount
from .scoring import Analysis, combine, level

PAUSES = [2, 10, 30, 60, 120, 180, 240, 360, 480, 720, 1440, 2880]   # минут между переводами
FEES = [0, 5, 10, 15, 20, 25, 30, 40, 50]                           # сколько процентов оставляет себе каждый посредник
AMOUNT = (50_000, 5_000_000)
AMOUNTS = [50_000, 100_000, 200_000, 300_000, 396_000, 500_000, 700_000, 900_000, 990_000, 1_500_000, 2_000_000, 3_000_000, 5_000_000]
PEOPLE = {"chain": (2, 8), "split": (2, 6), "ring": (2, 5), "spread": (2, 12)}  # подставных счетов в каждом плане
DROP_AGE = 14            # счета подставных людей обычно новые
FRIEND_ROWS = 12         # столько переводов каждого знакомого отправителя берём из файла
HISTORY = (5, 50)        # у отправителя должна быть обычная жизнь, с которой правила сравнивают сумму
CAUGHT_SHARE = 0.5       # схема поймана, если 70+ получила половина операций, так же считает quality.py


@dataclass
class Arena:
    """Обычный клиент из открытого файла, от имени которого играет человек."""
    sender: str
    history: pd.DataFrame
    very_big: float
    start: pd.Timestamp
    city: str
    age: float
    taken: set


def make_arena(analysis: Analysis) -> Arena:
    """Берём самого активного клиента без признаков риска: его прошлое не подсказывает правилам ответ."""
    tx, accounts = analysis.transactions, analysis.accounts
    low, high = HISTORY
    calm = accounts[(accounts["risk_score"] < 40) & accounts["sent_count"].between(low, high) & (accounts["received_count"] <= high)]
    start = tx["timestamp"].max().normalize() + timedelta(days=2, hours=11)
    taken = set(accounts["account"])
    if calm.empty:
        return Arena("Клиент", tx.iloc[:0][REQUIRED], very_big_amount(tx), start, "не указан", 400, taken)
    sender = calm.sort_values(["sent_count", "account"], ascending=[False, True])["account"].iloc[0]
    last = tx[tx["sender_account"] == sender].iloc[-1]
    # Переводы его знакомых тоже нужны: без них правила приняли бы обычные счета и магазины за пустые. Всех переводов магазина не берём, хватает начала
    friends = (set(tx.loc[tx["sender_account"] == sender, "receiver_account"]) | set(tx.loc[tx["receiver_account"] == sender, "sender_account"])) - {sender}
    near = [tx[(tx["sender_account"] == friend) | (tx["receiver_account"] == friend)].head(FRIEND_ROWS).index for friend in sorted(friends)]
    own = tx.index[(tx["sender_account"] == sender) | (tx["receiver_account"] == sender)]
    history = tx.loc[sorted(set(own).union(*near)), REQUIRED]
    return Arena(sender, history, very_big_amount(tx), start, last["city"], last["sender_account_age_days"], taken)


def make_moves(arena: Arena, plan: str, amount: int, people: int, pause: int, fee: int) -> pd.DataFrame:
    """Переводы схемы в том же виде, что и строки файла."""
    keep, wait, moves = 1 - fee / 100, timedelta(minutes=pause), []

    def name(text):
        while text in arena.taken:
            text += "*"
        return text

    def shares(total):
        """Делим на части в целых тенге так, чтобы вместе они дали ту же сумму: 5 000 000, а не 5 000 004."""
        marks = [round(total * i / people) for i in range(people + 1)]
        return [after - before for before, after in zip(marks, marks[1:])]

    drops = [name(f"Дроп {i + 1}") for i in range(people)]
    if plan == "spread":
        for i, (drop, part) in enumerate(zip(drops, shares(amount))):
            moves.append((arena.start + wait * i, arena.sender, drop, part))
    elif plan == "split":
        hub, collector = name("Делитель"), name("Сборщик")
        moves.append((arena.start, arena.sender, hub, amount))
        for i, (drop, part, back) in enumerate(zip(drops, shares(amount * keep), shares(amount * keep * keep))):
            sent = arena.start + wait + timedelta(minutes=i)
            moves.append((sent, hub, drop, part))
            moves.append((sent + wait, drop, collector, back))
    else:
        route, money = [arena.sender, *drops] + ([arena.sender] if plan == "ring" else []), amount
        for i, (sender, receiver) in enumerate(zip(route, route[1:])):
            moves.append((arena.start + wait * i, sender, receiver, money))
            money *= keep
    moves.sort(key=lambda move: move[0])
    return pd.DataFrame([{
        "transaction_id": name(f"Ход {i}"), "timestamp": when, "sender_account": sender, "receiver_account": receiver,
        "amount": float(max(1, round(money))), "channel": "mobile", "city": arena.city,
        "sender_account_age_days": arena.age if sender == arena.sender else DROP_AGE,
    } for i, (when, sender, receiver, money) in enumerate(moves, 1)])


def _judge(arena: Arena, moves: pd.DataFrame):
    """Те же правила и то же сложение баллов, что и для загруженного файла."""
    rows = pd.concat([arena.history, moves], ignore_index=True) if len(arena.history) else moves
    findings = run_rules(rows, arena.very_big)
    return [combine(findings.transactions.get(i, [])) for i in moves["transaction_id"]], findings


def _verdict(scores: list[int]) -> str:
    """Ничья: красная только часть схемы или правила насторожились, и хотя бы половина операций получила средний риск."""
    share, noticed = (sum(score >= least for score in scores) / len(scores) for least in (70, 40))
    return "caught" if share >= CAUGHT_SHARE else "partial" if share or noticed >= CAUGHT_SHARE else "slipped"


def play(arena: Arena, plan: str, amount: int, people: int, pause: int, fee: int) -> dict:
    """Одна попытка: что увидели правила в каждом переводе."""
    moves = make_moves(arena, plan, amount, people, pause, fee)
    judged, findings = _judge(arena, moves)
    scores = [score for score, _ in judged]
    moves = moves.assign(risk_score=scores, risk_level=[level(score) for score in scores], reasons=[why for _, why in judged])
    names = list(dict.fromkeys([*moves["sender_account"], *moves["receiver_account"]]))
    accounts = [(name, combine(findings.accounts.get(name, []))[0]) for name in names]
    accounts = pd.DataFrame([{"account": name, "risk_score": score, "risk_level": level(score)} for name, score in accounts])
    graph = build_graph(moves)
    last = moves.iloc[-1]
    arrived = moves.loc[moves["receiver_account"] == last["receiver_account"], "amount"].sum() if plan != "spread" else moves["amount"].sum()
    return {
        "verdict": _verdict(scores), "caught": sum(score >= 70 for score in scores), "total": len(scores), "sender": arena.sender,
        "average": round(sum(scores) / len(scores)), "highest": max(scores), "amount": amount, "arrived": float(arrived), "minutes": int((last["timestamp"] - moves["timestamp"].iloc[0]).total_seconds() // 60),
        "graph": {**describe(graph, layout_flow(graph), accounts), "steps": money_steps(moves)},
        "moves": [{"id": row.transaction_id, "from": row.sender_account, "to": row.receiver_account, "amount": row.amount,
                   "time": row.timestamp.isoformat(), "risk": row.risk_score, "reasons": row.reasons} for row in moves.itertuples()],
    }


def blind_spots(arena: Arena, plan: str, amount: int, people: int) -> dict:
    """Карта слепых зон: та же схема при всех паузах и комиссиях. В дроблении вместо комиссии число получателей."""
    low, high = PEOPLE[plan]
    across = list(range(low, high + 1)) if plan == "spread" else FEES
    cells = []
    for value in across:
        line = []
        for pause in PAUSES:
            size, fee = (value, 0) if plan == "spread" else (people, value)
            scores = [score for score, _ in _judge(arena, make_moves(arena, plan, amount, size, pause, fee))[0]]
            line.append({"risk": round(sum(scores) / len(scores)), "caught": sum(score >= 70 for score in scores), "total": len(scores), "verdict": _verdict(scores)})
        cells.append(line)
    return {"pauses": PAUSES, "across": across, "by": "people" if plan == "spread" else "fee", "cells": cells}


def _near(options: list, now: int) -> list:
    """Остальные значения, от ближайшего к выбранному: сначала один шаг ползунка, потом два."""
    at = min(range(len(options)), key=lambda i: abs(options[i] - now), default=0)
    return sorted(((abs(i - at), value) for i, value in enumerate(options) if value != now), key=lambda one: one[0])


def weak_spot(arena: Arena, plan: str, amount: int, people: int, pause: int, fee: int) -> dict:
    """Схему не поймали: какое правило сработало бы, если изменить что-то одно, и при каком значении.

    Ничего не угадываем: каждый соседний вариант проверяют те же правила.
    """
    chosen = {"amount": amount, "people": people, "pause": pause, "fee": fee}
    low, high = PEOPLE[plan]
    options = {"pause": PAUSES, "amount": AMOUNTS, "people": list(range(low, high + 1)), "fee": [] if plan == "spread" else FEES}
    found = []
    for what, values in options.items():
        for steps, value in _near(values, chosen[what]):
            moves = make_moves(arena, plan, **{**chosen, what: value})
            judged, findings = _judge(arena, moves)
            if _verdict([score for score, _ in judged]) == "caught":
                ours = set(moves["transaction_id"])
                kinds = [(len(ours & set(scheme.tx_ids)), scheme.kind) for scheme in findings.schemes if ours & set(scheme.tx_ids)]
                if what == "people" and not kinds:   # людей стало меньше, и первый перевод сам занял половину: путь денег никто не узнал
                    continue
                found.append((steps, what, value, max(kinds)[1] if kinds else "Необычная сумма"))
                break
    found.sort(key=lambda one: (one[3] == "Необычная сумма", one[0]))   # сначала правила, которые видят весь путь
    rule = found[0][3] if found else None
    return {"rule": rule, "changes": [{"what": what, "value": value} for _, what, value, kind in found if kind == rule]}
