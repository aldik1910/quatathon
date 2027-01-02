"""Робот-мошенник: программа сама придумывает схемы и ищет, где правила молчат.

Робот не знает правил. Он видит только исход каждой схемы, оставляет удачные, немного меняет их и пробует снова.
Потом сайт советует, как закрыть найденную лазейку, и сразу показывает цену: сколько честных переводов такая правка
отметила бы зря. Сама правка не включается: открытый файл, его оценки и results.csv не меняются.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import json
import random
from bisect import insort
from collections import Counter, namedtuple
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta
from functools import lru_cache
from itertools import product
from pathlib import Path
from statistics import median

import pandas as pd

from .duel import CAUGHT_SHARE, PEOPLE, Arena, _verdict
from .graph import build_graph, describe, layout_flow, money_steps
from .loader import REQUIRED
from .quality import HONEST, SCHEMES, make_world
from .rules import PAYROLL_PAUSE, Context, run_rules
from .scoring import analyze, combine, level

FILE = Path(__file__).parent.parent / "data" / "robot.json"
ROUND = 50              # схем в одном раунде
ROUNDS = 10             # раундов, вместе 500 схем
FRESH = 10              # столько схем в раунде робот придумывает с нуля, остальные переделывает из удачных
KEEP = 10               # столько лучших схем каждого плана робот помнит
LUCKY = 0.6             # как часто за основу берёт схему, которую не поймали
# Что робот может менять: название, самое маленькое и самое большое значение
LIMITS = {"amount": (500_000, 5_000_000), "people": (2, 12), "pause": (1, 10_080), "fee": (0, 25), "uneven": (0, 50),
          "hour": (0, 23), "purchases": (0, 2), "age": (5, 400), "seed": (0, 999_999)}
GENES = ("plan", *LIMITS)
Scheme = namedtuple("Scheme", GENES)
Row = namedtuple("Row", REQUIRED)

# Возможные правки правила «Раздача»: сколько новых людей, за сколько часов, во сколько раз часть больше обычной суммы
# и считать ли выплаты пачкой, которые похожи на зарплату
GUARDS = [{"people": people, "hours": hours, "ratio": ratio, "quick": quick}
          for quick, people, hours, ratio in product((False, True), (5, 6, 8), (72, 168, 336, 720), (1.5, 3))]
GUARD_TOTAL = 200_000   # меньшие суммы раздают и честно
CHEAP = 0.05            # советуем правку, от которой ложных тревог станет больше не сильнее чем на 5%
ALMOST = 0.9            # из правок, которые ловят почти одинаково, сравниваем с самой дешёвой
WORTH = 0.1               # более строгую правку показываем, если она ловит заметно больше: ещё десятую часть ушедших схем
USEFUL = 0.5   # совет показываем, если он ловит хотя бы половину ушедших схем
PRICE_SEEDS = range(500, 520)   # не те файлы, по которым судит «Проверка»


class Rows(list):
    """Правилам нужен только перебор строк. Без таблицы pandas одна схема проверяется примерно за миллисекунду."""
    def itertuples(self, index=False):
        return iter(self)


def invent(r: random.Random) -> Scheme:
    plan = r.choice(list(PEOPLE))
    return Scheme(plan, r.randint(50, 500) * 10_000, r.randint(*PEOPLE[plan]), min(10_080, round(2 ** r.uniform(0, 13.3))), r.randint(0, 25),
                  r.choice([0, 20, 50]), r.randint(0, 23), r.randint(0, 2), r.choice([5, 14, 60, 400]), r.randint(0, 999_999))


def change(scheme: Scheme, r: random.Random) -> Scheme:
    """Удачную схему немного меняем: от одного до трёх свойств."""
    other, new = invent(r), {}
    for name in r.sample(list(LIMITS), r.randint(1, 3)):
        low, high = PEOPLE[scheme.plan] if name == "people" else LIMITS[name]
        now = getattr(scheme, name)
        value = {"amount": lambda: round(now * r.uniform(0.6, 1.6), -4), "pause": lambda: round(now * 2 ** r.uniform(-2, 2)),
                 "people": lambda: now + r.choice([-2, -1, 1, 2]), "fee": lambda: now + r.randint(-6, 6)}.get(name, lambda: getattr(other, name))()
        new[name] = int(min(high, max(low, value)))
    return scheme._replace(**new)


def make_rows(arena: Arena, scheme: Scheme) -> tuple[list[Row], set]:
    """Операции схемы и номера тех, что несут деньги. Остальное это покупки, которыми подставные люди прикрываются."""
    plan, amount, people, pause, fee, uneven, hour, purchases, age, seed = scheme
    r, start = random.Random(seed), arena.start.normalize() + timedelta(hours=hour)
    near = lambda: r.uniform(1 - uneven / 100, 1 + uneven / 100)
    wait, keep = lambda: timedelta(minutes=max(1, round(pause * near()))), lambda: 1 - fee / 100 * near()

    def name(text):
        while text in arena.taken:
            text += "*"
        return text

    def cut(total):
        parts = [near() for _ in range(people)]
        return [total * part / sum(parts) for part in parts]

    drops, moves, moment = [name(f"Дроп {i + 1}") for i in range(people)], [], start
    if plan == "spread":
        for drop, part in zip(drops, cut(amount)):
            moves.append((moment, arena.sender, drop, part))
            moment += wait()
    elif plan == "split":
        hub, collector = name("Делитель"), name("Сборщик")
        moves.append((start, arena.sender, hub, amount))
        for drop, part in zip(drops, cut(amount * keep())):
            moment += wait()
            moves += [(moment, hub, drop, part), (moment + wait(), drop, collector, part * keep())]
    else:
        route, part = [arena.sender, *drops] + ([arena.sender] if plan == "ring" else []), amount
        for sender, receiver in zip(route, route[1:]):
            moves.append((moment, sender, receiver, part))
            moment += wait()
            part *= keep()
    cover = [(start - timedelta(days=r.randint(1, 20), minutes=r.randint(0, 600)), drop, name(f"Магазин {r.randint(1, 50)}"), r.randint(2, 15) * 1000)
             for drop in drops for _ in range(purchases)]
    rows, ours = [], set()
    for number, ((when, sender, receiver, total), real) in enumerate(sorted([(m, True) for m in moves] + [(m, False) for m in cover], key=lambda one: one[0][0]), 1):
        tx_id = name(f"{'Ход' if real else 'Покупка'} {number}")
        rows.append(Row(**{"transaction_id": tx_id, "timestamp": when, "sender_account": sender, "receiver_account": receiver, "amount": float(max(1, round(total))),
                           "channel": "mobile" if real else "card", "city": arena.city, "sender_account_age_days": arena.age if sender == arena.sender else age}))
        if real:
            ours.add(tx_id)
    return rows, ours


def new_people(ctx: Context) -> list[list]:
    """Для каждого счёта переводы тем, кому он раньше не платил: номер, время в часах, сумма и обычная сумма счёта до этого."""
    result = []
    for rows in ctx.sent.values():
        seen, before, parts = set(), [], []
        for row in rows:
            if row.receiver_account not in seen and row.receiver_account not in ctx.shops and len(before) >= 4:   # прошлого мало, сравнивать не с чем
                parts.append((row.transaction_id, row.timestamp.timestamp() / 3600, row.amount, median(before)))
            seen.add(row.receiver_account)
            insort(before, row.amount)
        if len(parts) >= GUARDS[0]["people"]:
            result.append(parts)
    return result


def marked(people: list[list], guard: dict) -> set:
    """Что отметило бы правило «Раздача» с такой правкой: много новых людей, даже если у них бывали покупки, а части не очень крупные."""
    found, pause = set(), PAYROLL_PAUSE.total_seconds() / 3600
    for parts in people:
        for i, (_, start, amount, usual) in enumerate(parts):
            least, group = guard["ratio"] * usual, []
            if amount < least:
                continue
            for part in parts[i:]:
                if part[1] - start > guard["hours"]:
                    break
                if part[2] >= least:
                    group.append(part)
            if len(group) < guard["people"] or sum(part[2] for part in group) < GUARD_TOTAL:
                continue
            # Выплаты одна за другой похожи на зарплату
            if guard["quick"] or median(b[1] - a[1] for a, b in zip(group, group[1:])) > pause:
                found.update(part[0] for part in group)
    return found


def _past(arena: Arena) -> list[Row]:
    return [Row(*row) for row in arena.history[REQUIRED].itertuples(index=False)]


def _everything(past: list, rows: list) -> Rows:
    return Rows(sorted([*past, *rows], key=lambda row: row.timestamp))


def judge(arena: Arena, past: list, scheme: Scheme) -> dict:
    """Те же правила и то же сложение баллов, что и для загруженного файла."""
    rows, ours = make_rows(arena, scheme)
    findings = run_rules(_everything(past, rows), arena.very_big)
    moves = [row for row in rows if row.transaction_id in ours]
    scores = [combine(findings.transactions.get(row.transaction_id, []))[0] for row in moves]
    # В раздаче доходит вся сумма, копейки от деления на части не считаем
    arrived = scheme.amount if scheme.plan == "spread" else sum(row.amount for row in moves if row.receiver_account == moves[-1].receiver_account)
    return {"scheme": scheme, "verdict": _verdict(scores), "average": sum(scores) / len(scores), "arrived": arrived}


def _success(one: dict) -> tuple:
    """Для робота лучше всего уйти и провести больше денег, а если поймали, набрать меньше баллов."""
    gone = one["verdict"] == "slipped"
    return gone, one["verdict"] == "partial", one["arrived"] if gone else -one["average"]


def fight(arena: Arena, seed: int) -> list[dict]:
    """Весь бой: раунд за раундом робот учится на том, что прошло."""
    r, past, best, played = random.Random(seed), _past(arena), [], []
    for _ in range(ROUNDS):
        lucky, schemes = [one for one in best if one["verdict"] == "slipped"], []
        for number in range(ROUND):
            parents = lucky if lucky and r.random() < LUCKY else best
            schemes.append(change(r.choice(parents)["scheme"], r) if parents and number >= FRESH else invent(r))
        now = [judge(arena, past, scheme) for scheme in schemes]
        played += now
        kept, best = Counter(), []
        for one in sorted({one["scheme"]: one for one in played}.values(), key=_success, reverse=True):
            if kept[one["scheme"].plan] < KEEP:
                kept[one["scheme"].plan] += 1
                best.append(one)
    return played


@lru_cache(maxsize=1)
def prices() -> dict:
    """Цена каждой правки на честных переводах. Посчитано заранее: python -m trace_lite.robot"""
    return json.loads(FILE.read_text(encoding="utf-8"))


def advise(arena: Arena, slipped: list[dict], tx: pd.DataFrame, context: Context) -> dict:
    """Какая правка поймала бы больше всего ушедших схем почти без новых ложных тревог, и какая ещё строже, но дороже. Правку, которая ловит меньше половины, не советуем."""
    past, worlds = _past(arena), []
    for one in slipped:
        rows, ours = make_rows(arena, one["scheme"])
        worlds.append((new_people(Context(_everything(past, rows), arena.very_big)), ours))
    options = []
    for guard, false in zip(GUARDS, prices()["false"]):   # если правка отметила половину переводов, схема поймана
        caught = sum(len(marked(people, guard) & ours) >= CAUGHT_SHARE * len(ours) for people, ours in worlds)
        options.append({**guard, "caught": caught, "false": false})
    cheap = max((one for one in options if one["false"] <= CHEAP * prices()["now"]), key=lambda one: (one["caught"], -one["false"]))
    most = max(options, key=lambda one: one["caught"])["caught"]
    strict = min((one for one in options if one["caught"] >= ALMOST * most), key=lambda one: (one["false"], -one["caught"]))
    useful, more = cheap["caught"] >= USEFUL * len(slipped), strict["caught"] - cheap["caught"] >= WORTH * len(slipped)
    red, guard = set(tx.loc[tx["risk_score"] >= 70, "transaction_id"]), {name: cheap[name] for name in GUARDS[0]}
    return {"advice": {**cheap, "in_file": len(marked(new_people(context), guard) - red)} if useful else None,
            "strict": strict if more and strict["caught"] >= USEFUL * len(slipped) else None}


def show(arena: Arena, scheme: Scheme) -> dict:
    """Одна схема целиком: граф и причина у каждого перевода."""
    rows, ours = make_rows(arena, scheme)
    findings = run_rules(_everything(_past(arena), rows), arena.very_big)
    moves = pd.DataFrame([row for row in rows if row.transaction_id in ours])
    judged = [combine(findings.transactions.get(i, [])) for i in moves["transaction_id"]]
    moves = moves.assign(risk_score=[score for score, _ in judged], risk_level=[level(score) for score, _ in judged], reasons=[why for _, why in judged])
    names = list(dict.fromkeys([*moves["sender_account"], *moves["receiver_account"]]))
    scores = [combine(findings.accounts.get(name, []))[0] for name in names]
    graph = build_graph(moves)
    return {"graph": {**describe(graph, layout_flow(graph), pd.DataFrame({"account": names, "risk_score": scores, "risk_level": map(level, scores)})), "steps": money_steps(moves)},
            "moves": [{"id": row.transaction_id, "from": row.sender_account, "to": row.receiver_account, "amount": row.amount,
                       "time": row.timestamp.isoformat(), "risk": row.risk_score, "reasons": row.reasons} for row in moves.itertuples()]}


def battle(arena: Arena, tx: pd.DataFrame, context: Context, seed: int) -> dict:
    """Ответ для страницы: все схемы по порядку, слабое место, совет и его цена."""
    played = fight(arena, seed)
    slipped = [one for one in played if one["verdict"] == "slipped"]
    weak, top = None, max(played, key=_success)
    if slipped:
        plan = Counter(one["scheme"].plan for one in slipped).most_common(1)[0][0]
        same = [one for one in slipped if one["scheme"].plan == plan]
        top = max(same, key=_success)
        weak = {"plan": plan, "count": len(same), "people": round(median(one["scheme"].people for one in same)), "covered": sum(one["scheme"].purchases > 0 for one in same)}
    return {"seed": seed, "verdicts": [one["verdict"] for one in played], "weak": weak,
            "best": {"plan": top["scheme"].plan, "arrived": top["arrived"], **show(arena, top["scheme"])},   # есть всегда: бой не кончается ничем
            **(advise(arena, slipped, tx, context) if slipped else {"advice": None, "strict": None}), "honest": prices()["honest"], "now": prices()["now"]}


def _price(seed: int) -> list:
    """На двух файлах, обычном и с честными похожими случаями: [честных операций, красных зря сейчас, сколько добавит каждая правка]."""
    honest, now, extra = 0, 0, [0] * len(GUARDS)
    for plants in (SCHEMES, HONEST):
        data = make_world(seed, plants)
        clean = data.drop(columns="label")
        good = set(data["transaction_id"]) if plants is HONEST else set(data.loc[data["label"] == "", "transaction_id"])
        scored = analyze(clean).transactions
        red, people = set(scored.loc[scored["risk_score"] >= 70, "transaction_id"]), new_people(Context(clean))
        honest, now = honest + len(good), now + len(red & good)
        extra = [count + len((marked(people, guard) & good) - red) for count, guard in zip(extra, GUARDS)]
    return [honest, now, extra]


def build() -> dict:
    with ProcessPoolExecutor() as pool:
        parts = list(pool.map(_price, PRICE_SEEDS))
    return {"honest": sum(part[0] for part in parts), "now": sum(part[1] for part in parts), "false": [sum(row) for row in zip(*(part[2] for part in parts))]}


if __name__ == "__main__":
    FILE.write_text(json.dumps(build()) + "\n", encoding="utf-8")
    print(f"Записано: {FILE}")
