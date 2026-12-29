"""Правила риска. Каждое правило возвращает сигналы: баллы и причину простыми словами.

Сильный сигнал (strong) - найдена целая схема или сочетание признаков, он сам даёт 70+.
Слабые сигналы по отдельности встречаются и у честных людей, поэтому без сильного
сигнала оценка не поднимается выше WEAK_LIMIT (см. scoring.py).
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace
from datetime import timedelta
from math import asin, cos, radians, sin, sqrt
from statistics import median

import networkx as nx
import pandas as pd

# Пороги собраны здесь, чтобы их было легко менять и объяснять
BIG_AMOUNT = 100_000          # крупная сумма, тенге
SCHEME_MIN_AMOUNT = 50_000    # меньшие суммы в цепочках и кольцах не ищем
TRANSIT_MIN_AMOUNT = 20_000
TRANSIT_WINDOW = timedelta(minutes=60)
TRANSIT_SHARE = (0.80, 1.00)  # какая часть полученного ушла дальше
# Три перевода подряд случайно совпадают редко, поэтому в цепочке условия мягче, чем для одного транзита
CHAIN_WINDOW = timedelta(hours=3)
CHAIN_SHARE = (0.70, 1.00)
# Дальше этих границ баллы падают плавно, а не до нуля: лишняя минута паузы не должна прятать цепочку
SLOW_CHAIN_WINDOW = timedelta(hours=12)
SLOW_CHAIN_SHARE = (0.50, 1.00)
SLOW_CHAIN_POINTS = (40, 80)
RING_WINDOW = timedelta(hours=72)
RING_MAX_LENGTH = 10          # больше счетов в кольце не ищем
SPLIT_WINDOW = timedelta(hours=3)          # за столько сумму раздали, и за столько же каждую часть переслали
SPLIT_PART_SHARE = (0.75, 1.00)
FAN_IN_SENDERS = 5
GATHERING_SENDERS = 8
MIN_HISTORY = 2               # столько других операций нужно, чтобы знать обычную сумму
FAN_IN_WINDOW = timedelta(hours=36)
SPREAD_RATIO = 5              # и каждая сумма во столько раз выше обычной для отправителя
SPREAD_RECEIVERS = 4          # столько разных людей получили суммы чуть ниже одного порога за сутки
SCATTER_WINDOW = timedelta(hours=72)       # раздача: деньги ушли новым людям частями меньше крупной суммы
SERIES_LIMIT_SHARE = 0.95     # серия сумм от 95% порога, одиночная сумма от 98%
ROUND_LIMITS = (50_000, 100_000, 200_000, 500_000, 1_000_000)
NIGHT_END_HOUR = 6
YOUNG_ACCOUNT_DAYS = 30
UNUSUAL_RATIO = 10            # во сколько раз сумма больше обычной, чтобы считать её необычной
SHOP_SENDERS = 10             # столько разных плательщиков обычно у магазина
MAX_SPEED_KMH = 900           # быстрее пассажирского самолёта
CITIES = {                    # широта, долгота
    "Актобе": (50.28, 57.17), "Астана": (51.17, 71.43), "Алматы": (43.24, 76.89),
    "Караганда": (49.80, 73.10), "Атырау": (47.11, 51.92), "Шымкент": (42.32, 69.59),
    "Уральск": (51.23, 51.37),
}


@dataclass(frozen=True)
class Signal:
    rule: str
    points: int
    text: str
    strong: bool = False


@dataclass
class Scheme:
    """Найденная схема: её показываем в списке и на графе."""
    kind: str
    tx_ids: list[str]
    accounts: list[str]


@dataclass
class Findings:
    transactions: dict = field(default_factory=lambda: defaultdict(list))
    accounts: dict = field(default_factory=lambda: defaultdict(list))
    schemes: list = field(default_factory=list)


def money(value: float) -> str:
    return f"{value:,.0f}".replace(",", "\u00a0") + "\u00a0₸"  # неразрывный пробел


def duration(start, end) -> str:
    total = round((end - start).total_seconds() / 60)
    if total < 1:
        return "один момент"
    if total < 120:
        return f"{total} мин"
    if total < 48 * 60:
        return f"{total / 60:.0f} ч"
    return f"{total / 1440:.0f} дн."


def plural(number: int, one: str, few: str, many: str) -> str:
    """1 раз, 2 раза, 5 раз"""
    if number % 10 == 1 and number % 100 != 11:
        word = one
    elif number % 10 in (2, 3, 4) and number % 100 not in (12, 13, 14):
        word = few
    else:
        word = many
    return f"{number} {word}"


def times(ratio: float) -> str:
    return plural(round(ratio), "раз", "раза", "раз")


def minutes(delta) -> int:
    return max(1, round(delta.total_seconds() / 60))


def distance_km(first: str, second: str) -> float:
    lat1, lon1, lat2, lon2 = map(radians, (*CITIES[first], *CITIES[second]))
    h = sin((lat2 - lat1) / 2) ** 2 + cos(lat1) * cos(lat2) * sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371 * asin(sqrt(h))


def median_of_others(amounts: list[float]) -> list[float]:
    """Для каждой суммы медиана всех остальных. Сортируем один раз, поэтому быстро и при тысячах операций."""
    ordered, left = sorted(amounts), len(amounts) - 1
    result = []
    for amount in amounts:
        place = bisect_left(ordered, amount)

        def other(index):
            return ordered[index if index < place else index + 1]

        result.append(other(left // 2) if left % 2 else (other(left // 2 - 1) + other(left // 2)) / 2)
    return result


def windows(rows: list, length: timedelta):
    """Для каждой операции границы окна [с неё, с неё + length] в списке по времени."""
    times = [row.timestamp for row in rows]
    for moment in times:
        yield bisect_left(times, moment), bisect_right(times, moment + length)


def crowded(rows: list, length: timedelta, name: str, minimum: int) -> dict:
    """Операции из всех окон, где встретилось хотя бы minimum разных счетов name."""
    found, seen, start, end, added = {}, Counter(), 0, 0, 0
    for low, high in windows(rows, length):
        for row in rows[end:high]:
            seen[getattr(row, name)] += 1
        for row in rows[start:low]:
            seen[getattr(row, name)] -= 1
            if not seen[getattr(row, name)]:
                del seen[getattr(row, name)]
        start, end = low, high
        if len(seen) >= minimum:
            found.update((row.transaction_id, row) for row in rows[max(low, added):high])
            added = high
    return found


class Context:
    """Общие заготовки, чтобы правила не считали одно и то же."""

    def __init__(self, df: pd.DataFrame, very_big: float | None = None):
        self.rows = list(df.itertuples(index=False))
        self.sent, self.received = defaultdict(list), defaultdict(list)
        for row in self.rows:
            self.sent[row.sender_account].append(row)
            self.received[row.receiver_account].append(row)
        self.shops = {
            account for account, rows in self.received.items()
            if len({row.sender_account for row in rows}) >= SHOP_SENDERS
        }
        self.ratio = {}  # во сколько раз сумма больше обычной (медианы остальных операций)
        self.very_big = very_big or very_big_amount(df)
        for rows in self.sent.values():
            if len(rows) > MIN_HISTORY:
                for row, usual in zip(rows, median_of_others([r.amount for r in rows])):
                    self.ratio[row.transaction_id] = row.amount / usual
        self.sent_times = {account: [row.timestamp for row in rows] for account, rows in self.sent.items()}

    def sent_after(self, account, moment, window):
        times = self.sent_times.get(account, [])
        return self.sent[account][bisect_right(times, moment):bisect_right(times, moment + window)] if times else []


def very_big_amount(df: pd.DataFrame) -> float:
    return max(BIG_AMOUNT, df["amount"].quantile(0.98))


# ---------- Схемы из нескольких операций ----------

def find_transit(ctx: Context, out: Findings):
    """Один транзит: деньги пришли и почти полностью ушли дальше в течение часа."""
    in_chains = {i for scheme in out.schemes if scheme.kind == "Цепочка посредников" for i in scheme.tx_ids}
    for row, onward in _onward(ctx, TRANSIT_WINDOW, TRANSIT_SHARE).values():
        if row.transaction_id in in_chains:  # звенья цепочки уже получили баллы за то же самое
            continue
        out.transactions[row.transaction_id].append(
            Signal("transit", 30, "Получатель отправил почти всю сумму дальше в течение часа"))
        out.transactions[onward.transaction_id].append(
            Signal("transit", 30, "Отправитель получил деньги и в течение часа почти все отправил дальше"))
        out.accounts[onward.sender_account].append(
            Signal("transit", 30, _passed_on(row, onward)))


def _onward(ctx: Context, window, share) -> dict:
    """Для каждого перевода: куда получатель отправил эти деньги дальше."""
    found = {}
    for row in ctx.rows:
        if row.amount < TRANSIT_MIN_AMOUNT:
            continue
        low, high = (part * row.amount for part in share)
        for candidate in ctx.sent_after(row.receiver_account, row.timestamp, window):
            if low <= candidate.amount <= high and candidate.receiver_account != row.sender_account:
                found[row.transaction_id] = (row, candidate)
                break
    return found


def _passed_on(row, onward) -> str:
    return (f"Получил {money(row.amount)} и через {minutes(onward.timestamp - row.timestamp)}"
            f" мин отправил дальше {onward.amount / row.amount:.0%}")


def find_chains(ctx: Context, out: Findings):
    """Цепочка посредников: от трёх переводов, деньги каждый раз быстро уходят дальше."""
    onward = _onward(ctx, CHAIN_WINDOW, CHAIN_SHARE)
    has_previous = {candidate.transaction_id for _, candidate in onward.values()}
    in_rings = {i for scheme in out.schemes if scheme.kind == "Кольцо" for i in scheme.tx_ids}
    for first in ctx.rows:
        if (first.transaction_id in has_previous or first.transaction_id not in onward
                or first.amount < SCHEME_MIN_AMOUNT):
            continue
        chain = [first]
        while chain[-1].transaction_id in onward:
            chain.append(onward[chain[-1].transaction_id][1])
        # кольцо - тоже цепочка, но его уже нашло своё правило
        if len(chain) < 3 or in_rings.intersection(row.transaction_id for row in chain):
            continue
        for step, row in enumerate(chain, 1):
            out.transactions[row.transaction_id].append(Signal(
                "chain", 80, f"Звено {step} из {len(chain)} в цепочке посредников: "
                "деньги быстро передаются со счёта на счёт", True))
        for previous, row in zip(chain, chain[1:]):
            out.accounts[row.sender_account].append(
                Signal("transit", 80, _passed_on(previous, row), True))
        out.accounts[first.sender_account].append(Signal(
            "chain_start", 50, "С этого счёта началась цепочка: владелец может быть пострадавшим"))
        out.accounts[chain[-1].receiver_account].append(Signal(
            "chain_end", 75, "Последний получатель в цепочке посредников", True))
        out.schemes.append(Scheme(
            "Цепочка посредников", [r.transaction_id for r in chain],
            [first.sender_account] + [r.receiver_account for r in chain]))


def _confidence(chain: list) -> float:
    """1 - цепочка быстрая и почти без потерь, 0 - на самой границе. Решает самое слабое звено."""
    worst = 1.0
    for previous, row in zip(chain, chain[1:]):
        pause = (row.timestamp - previous.timestamp - CHAIN_WINDOW) / (SLOW_CHAIN_WINDOW - CHAIN_WINDOW)
        lost = (CHAIN_SHARE[0] - row.amount / previous.amount) / (CHAIN_SHARE[0] - SLOW_CHAIN_SHARE[0])
        worst = min(worst, 1 - max(0, pause) - max(0, lost))
    return max(0.0, worst)


def find_slow_chains(ctx: Context, out: Findings):
    """Свой признак: цепочка с паузами до 12 часов или с большой комиссией. Чем дальше от обычной, тем меньше баллов."""
    in_schemes = {i for scheme in out.schemes for i in scheme.tx_ids}
    onward = {**_onward(ctx, SLOW_CHAIN_WINDOW, SLOW_CHAIN_SHARE), **_onward(ctx, CHAIN_WINDOW, CHAIN_SHARE)}
    onward = {i: pair for i, pair in onward.items() if i not in in_schemes and pair[1].transaction_id not in in_schemes
              and pair[0].amount >= SCHEME_MIN_AMOUNT}
    has_previous = {candidate.transaction_id for _, candidate in onward.values()}
    for tx_id in onward:
        if tx_id in has_previous:
            continue
        chain = [onward[tx_id][0]]
        while chain[-1].transaction_id in onward:
            chain.append(onward[chain[-1].transaction_id][1])
        if len(chain) < 3 or in_schemes.intersection(row.transaction_id for row in chain):
            continue
        low, high = SLOW_CHAIN_POINTS
        points = round(low + (high - low) * _confidence(chain))
        strong = points >= 70
        longest = max(row.timestamp - previous.timestamp for previous, row in zip(chain, chain[1:]))
        text = (f"цепочке посредников с паузами до {duration(chain[0].timestamp, chain[0].timestamp + longest)}"
                + ("" if strong else ": похоже на передачу денег, но связь слабая"))
        for step, row in enumerate(chain, 1):
            out.transactions[row.transaction_id].append(Signal("chain", points, f"Звено {step} из {len(chain)} в {text}", strong))
        for previous, row in zip(chain, chain[1:]):
            out.accounts[row.sender_account].append(Signal("transit", points, _passed_on(previous, row), strong))
        out.accounts[chain[0].sender_account].append(Signal(
            "chain_start", min(points, 50), "С этого счёта началась цепочка: владелец может быть пострадавшим"))
        out.accounts[chain[-1].receiver_account].append(Signal(
            "chain_end", max(points - 5, 40), "Последний получатель в цепочке посредников", points >= 75))
        if strong:
            in_schemes.update(row.transaction_id for row in chain)
            out.schemes.append(Scheme("Цепочка посредников", [r.transaction_id for r in chain],
                                      [chain[0].sender_account] + [r.receiver_account for r in chain]))


def find_rings(ctx: Context, out: Findings):
    """Свой признак: деньги прошли по кругу и вернулись к отправителю."""
    used = set()
    # Кольцо возможно только внутри группы счетов, где из каждого можно дойти до каждого. Остальные переводы не проверяем
    links = nx.DiGraph((row.sender_account, row.receiver_account) for row in ctx.rows)
    group = {account: number for number, accounts in enumerate(nx.strongly_connected_components(links))
             for account in accounts}
    inside = {row.transaction_id for row in ctx.rows if group[row.sender_account] == group[row.receiver_account]}

    def walk(path, tried):
        start, last = path[0], path[-1]
        # Этот перевод уже проверяли с таким же или большим запасом шагов: без этого плотный файл считался бы часами
        if tried.get(last.transaction_id, RING_MAX_LENGTH + 1) <= len(path):
            return None
        tried[last.transaction_id] = len(path)
        for row in ctx.sent_after(last.receiver_account, last.timestamp, RING_WINDOW):
            if (row.transaction_id not in inside or row.transaction_id in used
                    or row.timestamp - start.timestamp > RING_WINDOW
                    or not 0.85 <= row.amount / last.amount <= 1.05):
                continue
            if row.receiver_account == start.sender_account:
                if len(path) >= 2:
                    return path + [row]
            elif len(path) + 1 < RING_MAX_LENGTH and row.receiver_account not in {
                    r.sender_account for r in path}:
                ring = walk(path + [row], tried)
                if ring:
                    return ring
        return None

    for first in ctx.rows:
        if first.amount < SCHEME_MIN_AMOUNT or first.transaction_id in used or first.transaction_id not in inside:
            continue
        ring = walk([first], {})
        if not ring:
            continue
        accounts = [row.sender_account for row in ring]
        text = (f"Деньги прошли по кругу через {plural(len(accounts), 'счёт', 'счёта', 'счетов')} и вернулись к началу: "
                + " → ".join(accounts + accounts[:1]))
        for row in ring:
            used.add(row.transaction_id)
            out.transactions[row.transaction_id].append(Signal("ring", 80, text, True))
            out.accounts[row.sender_account].append(Signal("ring", 80, text, True))
        out.schemes.append(Scheme("Кольцо", [r.transaction_id for r in ring], accounts + accounts[:1]))


def find_split_and_collect(ctx: Context, out: Findings):
    """Свой признак: сумму разделили на части, а потом собрали на одном счёте."""
    for source in ctx.rows:
        if source.amount < BIG_AMOUNT:
            continue
        hub = source.receiver_account
        parts = ctx.sent_after(hub, source.timestamp, SPLIT_WINDOW)
        if not 0.7 <= sum(p.amount for p in parts) / source.amount <= 1.05:
            continue
        collectors = defaultdict(list)
        for part in parts:
            for row in ctx.sent_after(part.receiver_account, part.timestamp, SPLIT_WINDOW):
                if SPLIT_PART_SHARE[0] <= row.amount / part.amount <= SPLIT_PART_SHARE[1]:
                    collectors[row.receiver_account].append((part, row))
                    break
        for collector, pairs in collectors.items():
            middle = [part.receiver_account for part, _ in pairs]
            if len(set(middle)) < 2 or collector == hub:
                continue
            text = (f"{money(source.amount)} разделили на {plural(len(pairs), 'часть', 'части', 'частей')} через {hub} "
                    f"и снова собрали на {collector}")
            rows = [source] + [p for p, _ in pairs] + [r for _, r in pairs]
            for row in rows:
                out.transactions[row.transaction_id].append(Signal("split", 80, text, True))
            for account in [hub, *middle, collector]:
                out.accounts[account].append(Signal("split", 80, text, True))
            out.accounts[source.sender_account].append(Signal(
                "chain_start", 50, "Отсюда пришли деньги, которые потом разделили: "
                "владелец может быть пострадавшим"))
            out.schemes.append(Scheme("Разделили и собрали", [r.transaction_id for r in rows],
                                      [source.sender_account, hub, *middle, collector]))


def find_fan_in(ctx: Context, out: Findings):
    """Много людей прислали деньги на один счёт. Опаснее, если их сразу вывели."""
    for account, incoming in ctx.received.items():
        if account in ctx.shops and not ctx.sent[account]:
            continue
        times = [r.timestamp for r in incoming]
        for withdrawal in ctx.sent[account]:
            if withdrawal.amount < BIG_AMOUNT:
                continue
            window = incoming[bisect_left(times, withdrawal.timestamp - FAN_IN_WINDOW):bisect_left(times, withdrawal.timestamp)]
            senders = {r.sender_account for r in window}
            total = sum(r.amount for r in window)
            if (len(senders) < FAN_IN_SENDERS
                    or not 0.7 <= withdrawal.amount / total <= 1.05):
                continue
            text = (f"{plural(len(senders), 'отправитель прислал', 'отправителя прислали', 'отправителей прислали')} "
                    f"{money(total)} на {account}, "
                    f"потом {withdrawal.amount / total:.0%} вывели одним переводом")
            rows = window + [withdrawal]
            for row in rows:
                out.transactions[row.transaction_id].append(Signal("fan_in", 75, text, True))
            out.accounts[account].append(Signal("fan_in", 80, text, True))
            out.accounts[withdrawal.receiver_account].append(Signal(
                "fan_in_end", 50, f"Получил деньги, собранные на {account} от многих людей"))
            out.schemes.append(Scheme("Сбор и вывод", [r.transaction_id for r in rows],
                                      [*sorted(senders), account, withdrawal.receiver_account]))
            break
        else:
            find_gathering(account, incoming, out)


def find_gathering(account, incoming, out: Findings):
    """Много входящих за сутки, но деньги не вывели: слабый признак, возможна складчина."""
    for low, high in windows(incoming, timedelta(hours=24)):
        if high - low < GATHERING_SENDERS:
            continue
        day = incoming[low:high]
        people = len({r.sender_account for r in day})
        if people >= GATHERING_SENDERS:
            text = (f"За сутки {plural(people, 'человек', 'человека', 'человек')} перевели деньги на "
                    f"{account}. Деньги не вывели: возможно, общий сбор")
            for row in day:
                out.transactions[row.transaction_id].append(Signal("gathering", 25, text))
            out.accounts[account].append(Signal("gathering", 40, text))
            return


def find_series(ctx: Context, out: Findings):
    """Серия переводов разным людям: ночью - сильный признак, днём похоже на зарплату."""
    for account, rows in ctx.sent.items():
        night = [r for r in rows if r.timestamp.hour < NIGHT_END_HOUR]
        day = [r for r in rows if r.timestamp.hour >= NIGHT_END_HOUR]
        for group, window, minimum, is_night in (
            (night, timedelta(minutes=30), 4, True), (day, timedelta(minutes=60), 6, False),
        ):
            series = crowded(group, window, "receiver_account", minimum)
            if not series:
                continue
            if is_night:
                signal = Signal("night_series", 75, f"Серия из {plural(len(series), 'перевода', 'переводов', 'переводов')} разным "
                                f"получателям ночью, с {min(r.timestamp for r in series.values()):%H:%M}", True)
                out.schemes.append(Scheme("Ночная серия", list(series), [account] + [
                    r.receiver_account for r in series.values()]))
            else:
                signal = Signal("day_series", 25, f"Серия из {plural(len(series), 'перевода', 'переводов', 'переводов')} за короткое время. "
                                "Может быть выплатой зарплаты, проверьте назначение")
            for tx_id in series:
                out.transactions[tx_id].append(signal)
            out.accounts[account].append(signal)


def find_below_limit(ctx: Context, out: Findings):
    """Несколько сумм чуть ниже круглого порога одному получателю за сутки."""
    pairs, senders = defaultdict(list), defaultdict(list)
    for row in ctx.rows:
        limit = next((x for x in ROUND_LIMITS if SERIES_LIMIT_SHARE * x <= row.amount < x), None)
        if limit:
            pairs[row.sender_account, row.receiver_account, limit].append(row)
            senders[row.sender_account, limit].append(row)
    for (sender, receiver, limit), rows in pairs.items():
        series = {}
        for low, high in windows(rows, timedelta(hours=24)):
            if high - low >= 3:
                series.update({r.transaction_id: r for r in rows[low:high]})
        count = plural(len(series), "перевод", "перевода", "переводов")
        strong = Signal("below_limit", 75, f"Похоже на дробление: {count} чуть ниже {money(limit)} "
                        "одному получателю за сутки", True)
        weak = Signal("below_limit", 10, f"Сумма чуть ниже круглого порога {money(limit)}")
        for row in rows:
            if row.transaction_id in series:
                out.transactions[row.transaction_id].append(strong)
            elif row.amount >= 0.98 * limit:
                out.transactions[row.transaction_id].append(weak)
        if series:
            total = sum(r.amount for r in series.values())
            out.accounts[sender].append(strong)
            out.accounts[receiver].append(Signal(
                "below_limit_end", 50, f"Получил {money(total)} частями чуть ниже {money(limit)}"))
            out.schemes.append(Scheme("Дробление", list(series), [sender, receiver]))
    find_spread(ctx, senders, out)


def find_spread(ctx: Context, senders: dict, out: Findings):
    """Свой признак: те же суммы чуть ниже порога, но разным людям. Так обходят правило об одном получателе.

    Бывает и зарплатой, поэтому сам по себе признак слабый. Сильный он, когда счёт раньше жил иначе:
    суммы намного выше обычных, и все получатели новые.
    """
    in_schemes = {i for scheme in out.schemes for i in scheme.tx_ids}
    for (sender, limit), rows in senders.items():
        spread = crowded(rows, timedelta(hours=24), "receiver_account", SPREAD_RECEIVERS)
        if spread:
            people = plural(len({r.receiver_account for r in spread.values()}), "получателю", "получателям", "получателям")
            start = min(r.timestamp for r in spread.values())
            before = [r for r in ctx.sent[sender] if r.timestamp < start]
            usual = median([r.amount for r in before]) if len(before) >= 4 else None
            strong = bool(usual and min(r.amount for r in spread.values()) >= SPREAD_RATIO * usual
                          and not {r.receiver_account for r in before} & {r.receiver_account for r in spread.values()})
            signal = Signal("spread", 75 if strong else 50, f"Суммы чуть ниже {money(limit)} ушли {people} за сутки: "
                            + ("похоже на дробление, раньше счёт так не платил" if strong else "возможно дробление или одинаковая зарплата"), strong)
            if strong and not in_schemes & set(spread):
                out.schemes.append(Scheme("Дробление", list(spread), [sender, *(r.receiver_account for r in spread.values())]))
            for tx_id in spread:
                out.transactions[tx_id].append(signal)
            out.accounts[sender].append(signal)


def find_scatter(ctx: Context, out: Findings):
    """Свой признак: счёт за трое суток раздал деньги нескольким новым людям, и каждая часть намного выше обычной.

    Каждая часть не больше крупной суммы и не похожа на круглый порог, поэтому другие правила её не видят.
    Зарплату не трогаем, если счёт уже платил похожие суммы: сравниваем с его прошлым до раздачи.
    """
    known = {i for scheme in out.schemes for i in scheme.tx_ids}
    for sender, rows in ctx.sent.items():
        if len(rows) < SPREAD_RECEIVERS + 4:
            continue
        seen, parts = set(), []
        for i, row in enumerate(rows):
            is_new = row.receiver_account not in seen
            seen.add(row.receiver_account)
            if (i >= 4 and is_new and TRANSIT_MIN_AMOUNT <= row.amount <= BIG_AMOUNT
                    and row.receiver_account not in ctx.shops and row.transaction_id not in known):
                parts.append((i, row))
        # Обычную сумму берём до первой части раздачи, иначе сама раздача её поднимет
        found, start = {}, 0
        while start < len(parts):
            index, first = parts[start]
            usual = median(r.amount for r in rows[:index])
            group = [r for _, r in parts[start:] if r.timestamp - first.timestamp <= SCATTER_WINDOW and r.amount >= SPREAD_RATIO * usual]
            if len(group) >= SPREAD_RECEIVERS and sum(r.amount for r in group) >= BIG_AMOUNT and first in group:
                found.update({r.transaction_id: r for r in group})
                start += len(group)
            else:
                start += 1
        if not found:
            continue
        total = sum(r.amount for r in found.values())
        signal = Signal("scatter", 75, f"Счёт раздал {money(total)} {plural(len(found), 'новому получателю', 'новым получателям', 'новым получателям')} "
                        "частями намного выше обычной суммы. Проверьте, не зарплата ли это", True)
        for tx_id in found:
            out.transactions[tx_id].append(signal)
        out.accounts[sender].append(signal)
        out.schemes.append(Scheme("Раздача", list(found), [sender, *(r.receiver_account for r in found.values())]))


# ---------- Признаки одной операции ----------

def find_impossible_travel(ctx: Context, out: Findings):
    """Свой признак: карта использована в двух городах быстрее, чем можно долететь.

    Город сам по себе высокий риск не даёт: нужна ещё сумма выше обычной.
    """
    for account, rows in ctx.sent.items():
        cards = [r for r in rows if r.channel in ("card", "atm") and r.city in CITIES]
        for previous, row in zip(cards, cards[1:]):
            km = distance_km(previous.city, row.city)
            hours = max((row.timestamp - previous.timestamp).total_seconds() / 3600, 1 / 60)
            if km < 100 or km / hours < MAX_SPEED_KMH:
                continue
            ratio = ctx.ratio.get(row.transaction_id, 0)
            text = (f"Карта: {previous.city}, а через {minutes(row.timestamp - previous.timestamp)} мин "
                    f"уже {row.city} ({km:.0f} км), доехать невозможно")
            growth = row.amount / previous.amount
            strong = ratio >= 2 or growth >= 2
            if ratio >= 2:
                text += f"; сумма в {ratio:.1f} раза выше обычной"
            elif strong:
                text += f"; сумма в {growth:.1f} раза больше прошлой оплаты"
            signal = Signal("travel", 75 if strong else 40, text, strong)
            out.transactions[row.transaction_id].append(signal)
            out.accounts[account].append(signal)


def find_single_signs(ctx: Context, out: Findings):
    """Необычная сумма, новый получатель, ночь, новый счёт."""
    known = set()
    for row in ctx.rows:
        signals = []
        pair = (row.sender_account, row.receiver_account)
        is_new = pair not in known
        known.add(pair)
        ratio = ctx.ratio.get(row.transaction_id, 0)
        is_shop = row.receiver_account in ctx.shops

        if ratio >= 5 and row.amount >= SCHEME_MIN_AMOUNT:
            text = f"Сумма в {times(ratio)} выше обычной для счёта"
            # По двум прошлым суммам обычную видно хуже, поэтому превышение нужно вдвое больше
            enough_history = len(ctx.sent[row.sender_account]) >= 4 or ratio >= 2 * UNUSUAL_RATIO
            if ratio >= UNUSUAL_RATIO and is_new and not is_shop and enough_history:
                signals.append(Signal("amount", 70, text + ", получатель новый", True))
            else:
                if is_shop:
                    text += ". Получатель похож на магазин: возможна крупная покупка"
                signals.append(Signal("amount", 50 if ratio >= UNUSUAL_RATIO else 30, text))
                if is_new:
                    signals.append(Signal("new_receiver", 5, "Новый получатель"))
        elif row.transaction_id not in ctx.ratio and row.amount >= ctx.very_big:
            signals.append(Signal("amount", 40, "Одна из самых крупных сумм в файле, "
                                  "а истории счёта мало для сравнения"))
        if row.timestamp.hour < NIGHT_END_HOUR:
            signals.append(Signal("night", 10, f"Перевод в {row.timestamp:%H:%M} ночи"))
        if row.sender_account_age_days < YOUNG_ACCOUNT_DAYS and row.amount >= BIG_AMOUNT:
            signals.append(Signal("young", 20, f"Счёту всего {row.sender_account_age_days:.0f} дн., "
                                  "а сумма крупная"))
        out.transactions[row.transaction_id].extend(signals)
        out.accounts[row.sender_account].extend(signals)


ALL_RULES = [
    find_rings, find_chains, find_transit, find_split_and_collect, find_fan_in, find_series,
    find_below_limit, find_scatter, find_slow_chains, find_impossible_travel, find_single_signs,
]


def soften_victims(out: Findings):
    """Счёт, с которого увели деньги, может принадлежать пострадавшему.

    Крупный перевод, ночную серию или оплату в другом городе мог сделать мошенник, который получил доступ
    к счёту. Поэтому сами операции остаются рискованными, а счёт владельца только за это красным не становится.
    """
    for account, signals in out.accounts.items():
        out.accounts[account] = [replace(s, strong=False) if s.rule in ("amount", "night_series", "travel", "scatter") else s
                                 for s in signals]


def run_rules(df: pd.DataFrame, very_big: float | None = None) -> Findings:
    ctx, findings = Context(df, very_big), Findings()
    for rule in ALL_RULES:
        rule(ctx, findings)
    soften_victims(findings)
    return findings
