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
SLOW_CHAIN_WINDOW = timedelta(hours=24)
SLOW_CHAIN_SHARE = (0.50, 1.00)
SLOW_CHAIN_POINTS = (40, 80)
PASSING_WINDOW = timedelta(hours=72)   # через пустые счета, которые только передали деньги дальше, цепочку ищем и с такими паузами
PASSING_POINTS = 75
DOUBT_POINTS = 60             # похоже на схему, но так же поступают и честные люди: средний риск, не красный
SETTLED_POINTS = 70           # цепочка через обычные счета с историей: возможно, родственники
MAX_OPTIONS = 200             # столько следующих переводов счёта проверяем как продолжение цепочки
RING_WINDOW = timedelta(hours=168)
RING_SHARE = (0.70, 1.05)     # какая часть суммы каждый раз идёт дальше
FRIENDS_RING = timedelta(hours=48)   # трое знакомых со своей историей дольше этого могли просто занимать друг другу
RING_MAX_LENGTH = 10          # больше счетов в кольце не ищем
SPLIT_WINDOW = timedelta(hours=3)          # за столько сумму раздали, и за столько же каждую часть переслали
SPLIT_EMPTY_WINDOW = timedelta(hours=24)    # через пустые счета части ищем дольше
SPLIT_PART_SHARE = (0.75, 1.00)
SPLIT_EMPTY_SHARE = 0.6       # а если все посредники только передали эти деньги, видно и большую комиссию, и паузы до PASSING_WINDOW
FAN_IN_SENDERS = 5
YOUNG_FAN_IN_SENDERS = 3      # если счёт новый
CASH_OUT_WINDOW = timedelta(hours=24)  # за столько собранное вывели частями
EMPTY_FAN_IN_SENDERS = 4      # если собранное ушло на пустой счёт
GATHERING_SENDERS = 8
MIN_HISTORY = 2               # столько других операций нужно, чтобы знать обычную сумму
FAN_IN_WINDOW = timedelta(hours=36)
SURE_FAN_IN_WINDOW = timedelta(hours=48)   # если счёт новый или деньги ушли на пустой, ждём дольше и берём суммы от 50 000
QUICK_FAN_IN_SENDERS = 3      # или если деньги почти целиком ушли за QUICK_OUT, а других поступлений у счёта почти нет
QUICK_OUT = timedelta(hours=3)
QUICK_SHARE = (0.8, 1.0)
QUICK_INCOME = 0.6            # сбор это столько всех денег, которые счёт получил за время файла
REGULAR_PAYERS = 3            # столько людей платят счёту и в другие дни, и больше, чем собрали сейчас: похоже на продавца
NET_WINDOW = timedelta(hours=24)       # за столько посредник передаёт полученное дальше
NET_SHARE = (0.75, 1.00)      # и такую часть
NET_ACCOUNTS = 3              # столько счетов передают деньги одному и тому же
NET_REPEATS = 2               # каждый хотя бы столько раз. Если счетов больше трёх, хватает и одного
NET_PAUSE = timedelta(days=14)         # после такого перерыва это уже другая история
NET_MIN_AMOUNT = 10_000
NET_INCOME = 0.5              # посредники принесли не меньше половины всех денег, которые пришли на общий счёт
PILE_PARTS = 8                # накопление: столько похожих сумм от одного отправителя
PILE_WINDOW = timedelta(days=30)       # за такое время
PILE_ALIKE = (0.5, 1.75)      # похожая сумма: во столько раз меньше или больше средней из них
PILE_MIN = 500_000            # всего столько: карманные деньги и оплата жилья выглядят так же, но суммы меньше
PILE_EXITS = 2                # и столько крупных переводов дальше
PILE_SHARE = (0.6, 1.3)       # ушла такая часть накопленного. Больше 100%, если на счёте уже что-то лежало
EXIT_RATIO = 2                # крупный перевод дальше: во столько раз больше обычной части
REGULAR_BEFORE = timedelta(days=7)     # постоянный получатель: ему платили раньше, чем за неделю до этого,
REGULAR_SPAN = timedelta(days=20)      # и хотя бы в двух разных месяцах, а не одной серией
EXIT_WINDOW = timedelta(days=7)        # и не позже чем через столько после последнего прихода
SPREAD_RATIO = 5              # и каждая сумма во столько раз выше обычной для отправителя
SPREAD_RECEIVERS = 4          # раздача: столько новых людей получили деньги
EMPTY_RATIO = 3                  # если все получатели пустые счета, хватает меньшего: суммы в 3 раза выше обычной
EMPTY_PART = 10_000              # части от этой суммы, а всего от 50 000
EMPTY_RECEIVERS = 3              # и трёх человек
PAYROLL_PAUSE = timedelta(minutes=15)  # выплаты пачкой, одна за другой, похожи на зарплату
SCATTER_WINDOW = timedelta(hours=72)       # за такое время
DOUBT_SCATTER_WINDOW = timedelta(days=7)   # части небольшие или паузы длиннее: так дарят и подарки, поэтому только средний риск
DOUBT_SCATTER_PAUSE = timedelta(hours=24)  # реже, чем раз в сутки, платят и мастерам: обычная пауза между частями должна быть короче
DOUBT_PART = 4_000               # части от этой суммы, а все вместе от 50 000 и в SPREAD_RATIO раз выше обычной
SERIES_LIMIT_SHARE = 0.95     # серия сумм от 95% порога, одиночная сумма от 98%
ROUND_LIMITS = (50_000, 100_000, 200_000, 500_000, 1_000_000)
NIGHT_END_HOUR = 6
NIGHT_RECEIVERS = 4           # столько разных людей получили деньги ночью за полчаса
NIGHT_NEW_RECEIVERS = 3       # трём новым с суммами намного выше обычной: средний риск
SAME_RECEIVER_PARTS = 3       # столько сумм чуть ниже порога одному получателю за сутки
EMPTY_RECEIVER_PARTS = 2      # а если у получателя нет других операций, средний риск уже с двух
TRAVEL_RATIO = 2              # и сумма во столько раз больше обычной или прошлой оплаты
YOUNG_ACCOUNT_DAYS = 30
UNUSUAL_RATIO = 10            # во сколько раз сумма больше обычной, чтобы считать её необычной
LONE_UNUSUAL_RATIO = 15       # если получатель обычный счёт, второго факта нет, и сумма нужна намного реже
ABOVE_BIGGEST = 3             # обычному получателю: ещё и во столько раз больше самой крупной прошлой суммы
EMPTY_UNUSUAL_RATIO = 5       # хватает меньшего, если счёт пустой и была ночь или деньги сразу ушли дальше
PASSED_WINDOW = timedelta(hours=24)    # за столько получатель переслал деньги дальше
FUNDED_WINDOW = timedelta(hours=72)    # за столько до перевода на счёт пришли деньги на эту сумму
RESTED = timedelta(hours=4)   # и пролежали не меньше
FUNDED_SHARE = 0.8            # не меньше такой её части
SUPPORT_TIMES = 3             # столько раз один и тот же человек присылал деньги за SUPPORT_WINDOW: это постоянная помощь
SUPPORT_WINDOW = timedelta(days=30)
SHARED_WINDOW = timedelta(hours=12)    # за столько несколько человек прислали ровно одну и ту же сумму: складчина
LIVED_DAYS = 90               # у одного родственника история может быть короче, но счёт не новый
OWN_LIFE_SHARE = 0.05         # трата от такой части полученного могла быть сделана из него
WHOLE_SHARE = 0.995           # родственник передаёт деньги целиком, посредник оставляет себе комиссию
POOL_SHARE = 0.8              # складчина: такая часть переводов ровно одинаковая
SHOP_SENDERS = 10             # столько разных плательщиков обычно у магазина
CAR_KMH = 130                 # быстрее этого по прямой на машине не проехать
PLANE_KMH = 900               # скорость пассажирского самолёта
AIRPORT_HOURS = 1             # и хотя бы час на посадку и дорогу из аэропорта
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
    note: str = ""  # что ещё нужно знать аналитику, например что путь денег был не единственным


@dataclass
class Findings:
    transactions: dict = field(default_factory=lambda: defaultdict(list))
    accounts: dict = field(default_factory=lambda: defaultdict(list))
    schemes: list = field(default_factory=list)
    doubts: list = field(default_factory=list)   # переводы со средним риском, которые всё равно стоит разобрать отдельным делом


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
    return f"{total / 1440:.0f} дн"   # без точки, как «мин» и «ч»: в конце предложения получалось «дн..»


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


def fastest_hours(km: float) -> float:
    """За сколько часов можно добраться: на машине или самолётом, что быстрее."""
    return min(km / CAR_KMH, AIRPORT_HOURS + km / PLANE_KMH)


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


def crowded(rows: list, length: timedelta, name: str, minimum: int) -> list[list]:
    """Серии: окна, где встретилось хотя бы minimum разных значений name.

    Окна с общими операциями это одна серия. Если общих операций нет, это независимые серии: у каждой свой
    счёт переводов, своё время и своё дело. Иначе две ночи с разницей в месяц превратились бы в одну историю.
    """
    found, seen, start, end, last = [], Counter(), 0, 0, 0
    for low, high in windows(rows, length):
        for row in rows[end:high]:
            seen[getattr(row, name)] += 1
        for row in rows[start:low]:
            seen[getattr(row, name)] -= 1
            if not seen[getattr(row, name)]:
                del seen[getattr(row, name)]
        start, end = low, high
        if len(seen) >= minimum:
            if found and low < last:
                found[-1].extend(rows[last:high])
            else:
                found.append(rows[low:high])
            last = high
    return found


def add_account_series(out: Findings, account: str, signals: list[Signal]):
    """Причина у счёта одна, поэтому при нескольких независимых сериях говорим, сколько их всего."""
    if not signals:
        return
    main = max(signals, key=lambda s: s.points)
    if len(signals) > 1:
        main = replace(main, text=f"{main.text}. Отдельных случаев у счёта: {len(signals)}")
    out.accounts[account].append(main)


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
        # Настоящий магазин деньги только получает. Сборщик тоже получает от многих, но потом отправляет дальше
        self.only_receive = {account for account in self.shops if not self.sent.get(account)}
        self.ratio = {}  # во сколько раз сумма больше обычной (медианы остальных операций)
        self.very_big = very_big or very_big_amount(df)
        for rows in self.sent.values():
            if len(rows) > MIN_HISTORY:
                for row, usual in zip(rows, median_of_others([r.amount for r in rows])):
                    self.ratio[row.transaction_id] = row.amount / usual
        # Пустой счёт получил деньги один раз и больше ничего не делал. Проходной один раз получил и один раз отправил
        self.empty = {account for account, rows in self.received.items() if len(rows) == 1 and not self.sent.get(account)}
        self.passing = {account for account, rows in self.received.items() if len(rows) == 1 and len(self.sent.get(account, ())) == 1}
        self.family = set()  # переводы, которые правило цепочки приняло за помощь родственников
        self.pooled = set()  # покупки, на которые скинулись: их объяснило правило сбора
        self.sent_times = {account: [row.timestamp for row in rows] for account, rows in self.sent.items()}

    def settled(self, account, inside) -> bool:
        """Обычный счёт: старше полугода, и у него есть своя жизнь вне этих переводов."""
        sent = self.sent.get(account, [])
        others = sum(row.transaction_id not in inside for row in sent + self.received.get(account, []))
        return others >= 3 and bool(sent) and min(row.sender_account_age_days for row in sent) >= 180

    def regular(self, sender, receiver, moment) -> bool:
        """Постоянный получатель: отправитель платил ему и раньше, не только в эти дни."""
        before = [row.timestamp for row in self.sent.get(sender, ()) if row.receiver_account == receiver and row.timestamp <= moment - REGULAR_BEFORE]
        return bool(before) and before[-1] - before[0] >= REGULAR_SPAN

    def moved_on(self, row):
        """Получатель, у которого в файле только этот приход и один расход, быстро отправил почти всё дальше."""
        if row.receiver_account not in self.passing:
            return None
        onward = self.sent[row.receiver_account][0]
        quick = timedelta(0) < onward.timestamp - row.timestamp <= PASSED_WINDOW
        return onward if quick and CHAIN_SHARE[0] <= onward.amount / row.amount <= 1 and onward.receiver_account not in self.shops else None

    def passed_by(self, row) -> bool:
        """Почти такая же сумма пришла отправителю меньше 4 часов назад: он не платит из своих денег, а передаёт чужие."""
        return any(timedelta(0) < row.timestamp - r.timestamp <= RESTED and CHAIN_SHARE[0] <= row.amount / r.amount <= 1
                   for r in self.received.get(row.sender_account, ()) if r.sender_account != row.receiver_account)

    def funded(self, row) -> bool:
        """Деньги на этот перевод недавно пришли на счёт: человек платит не из накоплений, а передаёт присланное.

        Деньги должны пролежать на счёте хотя бы 4 часа: быстрее их передают и посредники."""
        came = sum(r.amount for r in self.received.get(row.sender_account, ())
                   if RESTED < row.timestamp - r.timestamp <= FUNDED_WINDOW and r.sender_account != row.receiver_account)
        return came >= FUNDED_SHARE * row.amount

    def supported(self, row) -> bool:
        """Платит из денег, которые ему постоянно присылают: студент оплачивает жильё тем, что месяц присылали родители."""
        came = defaultdict(list)
        for r in self.received.get(row.sender_account, ()):
            if timedelta(0) < row.timestamp - r.timestamp <= SUPPORT_WINDOW and r.sender_account != row.receiver_account:
                came[r.sender_account].append(r.amount)
        return sum(sum(amounts) for amounts in came.values() if len(amounts) >= SUPPORT_TIMES) >= row.amount

    def ordinary(self, row) -> bool:
        """Получатель жил обычной жизнью и без этих денег. Заметные траты после них своей жизнью не считаем: так раздают полученное."""
        after = {r.transaction_id for r in self.sent.get(row.receiver_account, ()) if r.timestamp > row.timestamp and r.amount >= OWN_LIFE_SHARE * row.amount}
        return self.settled(row.receiver_account, {row.transaction_id, *after})

    def cashed_out(self, row) -> bool:
        """Получатель за трое суток отправил деньги на пустой счёт: так выводят и через чужой обычный счёт."""
        return any(r.receiver_account in self.empty and r.amount >= SCHEME_MIN_AMOUNT for r in self.sent_after(row.receiver_account, row.timestamp, FUNDED_WINDOW))

    def shared(self, row) -> bool:
        """Складчина: обычному счёту с историей несколько человек прислали ровно одну и ту же сумму.

        Если деньги потом ушли на пустой счёт, это уже не складчина: так выводят и деньги обманутых людей."""
        if self.cashed_out(row):
            return False
        same = [r for r in self.received[row.receiver_account] if r.amount == row.amount and abs(r.timestamp - row.timestamp) <= SHARED_WINDOW]
        return len({r.sender_account for r in same}) >= 2 and self.settled(row.receiver_account, {r.transaction_id for r in same})

    def sent_after(self, account, moment, window, limit=None):
        times = self.sent_times.get(account, [])
        if not times:
            return []
        start, end = bisect_right(times, moment), bisect_right(times, moment + window)
        return self.sent[account][start:min(end, start + limit) if limit else end]


def very_big_amount(df: pd.DataFrame) -> float:
    return max(BIG_AMOUNT, df["amount"].quantile(0.98))


# ---------- Схемы из нескольких операций ----------

def find_transit(ctx: Context, out: Findings):
    """Один транзит: деньги пришли и почти полностью ушли дальше в течение часа."""
    in_chains = {i for scheme in out.schemes if scheme.kind == "Цепочка посредников" for i in scheme.tx_ids}
    by_id = {row.transaction_id: row for row in ctx.rows}
    for tx_id, options in _links(ctx, TRANSIT_WINDOW, TRANSIT_SHARE).items():
        if tx_id in in_chains:  # звенья цепочки уже получили баллы за то же самое
            continue
        row, onward = by_id[tx_id], options[0]
        out.transactions[row.transaction_id].append(
            Signal("transit", 30, "Получатель отправил почти всю сумму дальше в течение часа"))
        out.transactions[onward.transaction_id].append(
            Signal("transit", 30, "Отправитель получил деньги и в течение часа почти все отправил дальше"))
        out.accounts[onward.sender_account].append(
            Signal("transit", 30, _passed_on(row, onward)))


def _links(ctx: Context, window, share, skip=frozenset(), smallest=TRANSIT_MIN_AMOUNT) -> dict:
    """Для каждого перевода все переводы, которыми получатель мог отправить эти деньги дальше. Сначала самый похожий."""
    found = {}
    for row in ctx.rows:
        if row.amount < smallest or row.transaction_id in skip:
            continue
        low, high = (part * row.amount for part in share)
        options = [other for other in ctx.sent_after(row.receiver_account, row.timestamp, window, MAX_OPTIONS)
                   if low <= other.amount <= high and other.receiver_account != row.sender_account
                   and other.transaction_id not in skip]
        if options:
            # Похож тот, что ушёл быстрее и почти без потерь
            found[row.transaction_id] = sorted(
                options, key=lambda other: (other.timestamp - row.timestamp) / window + 1 - other.amount / row.amount)
    return found


def _longest_chains(ctx: Context, links: dict, smallest=SCHEME_MIN_AMOUNT):
    """Все цепочки от трёх переводов вместе с номерами шагов, где деньги могли пойти и по другому пути.

    Если счёт отправил дальше несколько похожих сумм, первая может вести в тупик. Поэтому проверяем каждое продолжение:
    идём от последних переводов к первым и для каждого запоминаем, сколько звеньев ещё впереди. Затем берём самый
    длинный путь, а из равных тот, где деньги ушли быстрее и с меньшей потерей. Один перевод входит только в одну цепочку.
    """
    used = set()
    while True:
        ahead, following = {}, {}
        for row in reversed(ctx.rows):
            free = [other for other in links.get(row.transaction_id, ()) if other.transaction_id not in used]
            if free:
                following[row.transaction_id] = max(free, key=lambda other: ahead[other.transaction_id])
            ahead[row.transaction_id] = 1 + (ahead[following[row.transaction_id].transaction_id] if free else 0)
        found = False
        starts = [row for row in ctx.rows if ahead[row.transaction_id] >= 3 and row.amount >= smallest
                  and row.transaction_id not in used]
        for first in sorted(starts, key=lambda row: -ahead[row.transaction_id]):
            chain = [first]
            while chain[-1].transaction_id in following:
                chain.append(following[chain[-1].transaction_id])
            if used.intersection(row.transaction_id for row in chain):
                continue  # часть пути уже занята: пересчитаем остаток на следующем круге
            forks = [step for step, row in enumerate(chain[:-1], 1) if len(links[row.transaction_id]) > 1]
            used.update(row.transaction_id for row in chain)
            found = True
            yield chain, forks
        if not found:
            return


def _fork_note(chain: list, forks: list) -> str:
    if not forks:
        return ""
    accounts = ", ".join(dict.fromkeys(chain[step - 1].receiver_account for step in forks))
    return f"У {accounts} было несколько подходящих переводов дальше. Мы проверили все и показали самый длинный путь."


def _passed_on(row, onward) -> str:
    return (f"Получил {money(row.amount)} и через {minutes(onward.timestamp - row.timestamp)}"
            f" мин отправил дальше {onward.amount / row.amount:.0%}")


SETTLED_NOTE = ". Но это обычные счета с историей: возможно, родственники"


def _all_settled(ctx: Context, chain: list) -> bool:
    inside = {row.transaction_id for row in chain}
    return all(ctx.settled(row.receiver_account, inside) for row in chain)


def _family(ctx: Context, chain: list) -> bool:
    """Деньги прошли целиком через обычные счета. У одного из них история может быть короче, но счёт не новый и не пустой."""
    if not _handed_whole(chain):
        return False
    inside = {row.transaction_id for row in chain}
    unsure = [row.receiver_account for row in chain if not ctx.settled(row.receiver_account, inside)]
    if len(unsure) != 1:
        return not unsure
    sent = ctx.sent.get(unsure[0], [])
    others = sum(row.transaction_id not in inside for row in sent + ctx.received[unsure[0]])
    return others >= 2 and all(row.sender_account_age_days >= LIVED_DAYS for row in sent)


def _handed_whole(chain: list) -> bool:
    """Каждый передал дальше всю сумму и ничего не оставил себе: посредники за перевод берут комиссию."""
    return all(row.amount >= WHOLE_SHARE * previous.amount for previous, row in zip(chain, chain[1:]))


def _add_family_chain(ctx: Context, chain: list, out: Findings):
    """Все счета обычные, и деньги прошли целиком: это похоже на помощь родственников, поэтому средний риск и дела нет."""
    ctx.family.update(row.transaction_id for row in chain)
    text = "цепочке, но это обычные счета с историей, и сумму передали целиком: похоже на помощь родственников"
    for step, row in enumerate(chain, 1):
        out.transactions[row.transaction_id].append(Signal("chain", DOUBT_POINTS, f"Звено {step} из {len(chain)} в {text}"))
    for previous, row in zip(chain, chain[1:]):
        out.accounts[row.sender_account].append(Signal("transit", DOUBT_POINTS, _passed_on(previous, row)))


def find_chains(ctx: Context, out: Findings):
    """Цепочка посредников: от трёх переводов, деньги каждый раз быстро уходят дальше."""
    # кольцо - тоже цепочка, но его уже нашло своё правило
    in_rings = {i for scheme in out.schemes if scheme.kind == "Кольцо" for i in scheme.tx_ids}
    for chain, forks in _longest_chains(ctx, _links(ctx, CHAIN_WINDOW, CHAIN_SHARE, in_rings)):
        first, settled = chain[0], _all_settled(ctx, chain)
        if _family(ctx, chain):
            _add_family_chain(ctx, chain, out)
            continue
        for step, row in enumerate(chain, 1):
            out.transactions[row.transaction_id].append(Signal(
                "chain", SETTLED_POINTS if settled else 80, f"Звено {step} из {len(chain)} в цепочке посредников: "
                "деньги быстро передаются со счёта на счёт"
                + (SETTLED_NOTE if settled else ""), True))
        for previous, row in zip(chain, chain[1:]):
            out.accounts[row.sender_account].append(
                Signal("transit", 80, _passed_on(previous, row), True))
        out.accounts[first.sender_account].append(Signal(
            "chain_start", 50, "С этого счёта началась цепочка: владелец может быть пострадавшим"))
        out.accounts[chain[-1].receiver_account].append(Signal(
            "chain_end", 75, "Последний получатель в цепочке посредников", True))
        out.schemes.append(Scheme(
            "Цепочка посредников", [r.transaction_id for r in chain],
            [first.sender_account] + [r.receiver_account for r in chain], _fork_note(chain, forks)))


def _confidence(chain: list) -> float:
    """1 - цепочка быстрая и почти без потерь, 0 - на самой границе. Решает самое слабое звено."""
    worst = 1.0
    for previous, row in zip(chain, chain[1:]):
        pause = (row.timestamp - previous.timestamp - CHAIN_WINDOW) / (SLOW_CHAIN_WINDOW - CHAIN_WINDOW)
        lost = (CHAIN_SHARE[0] - row.amount / previous.amount) / (CHAIN_SHARE[0] - SLOW_CHAIN_SHARE[0])
        worst = min(worst, 1 - max(0, pause) - max(0, lost))
    return max(0.0, worst)


def find_slow_chains(ctx: Context, out: Findings):
    """Продолжение правила цепочки: паузы до суток или большая комиссия. Чем дальше от обычной, тем меньше баллов."""
    # Самый ясный случай: посредники только передали эти деньги и больше ничего не делали. Тут не важно, что они ждали
    known = {i for scheme in out.schemes for i in scheme.tx_ids}
    passing = {i: near for i, options in _links(ctx, PASSING_WINDOW, CHAIN_SHARE, known).items()
               if (near := [other for other in options if other.sender_account in ctx.passing])}
    for chain, forks in _longest_chains(ctx, passing, TRANSIT_MIN_AMOUNT):
        _add_slow_chain(ctx, chain, forks, out, PASSING_POINTS)
    # Сначала цепочки, которые почти не выходят за обычные границы, потом те, где связь слабее
    for least in (0.75, 0):
        in_schemes = {i for scheme in out.schemes for i in scheme.tx_ids}
        links = _links(ctx, SLOW_CHAIN_WINDOW, SLOW_CHAIN_SHARE, in_schemes, SCHEME_MIN_AMOUNT)
        if least:
            by_id = {row.transaction_id: row for row in ctx.rows}
            links = {i: near for i, options in links.items()
                     if (near := [other for other in options if _confidence([by_id[i], other]) >= least])}
        for chain, forks in _longest_chains(ctx, links):
            _add_slow_chain(ctx, chain, forks, out)


def _add_slow_chain(ctx: Context, chain: list, forks: list, out: Findings, least: int = 0):
    low, high = SLOW_CHAIN_POINTS
    points = max(least, round(low + (high - low) * _confidence(chain)))
    settled = _all_settled(ctx, chain)
    if points >= 70 and _family(ctx, chain):
        return _add_family_chain(ctx, chain, out)
    points = min(points, SETTLED_POINTS) if settled else points
    strong = points >= 70
    longest = max(row.timestamp - previous.timestamp for previous, row in zip(chain, chain[1:]))
    text = (f"цепочке посредников с паузами до {duration(chain[0].timestamp, chain[0].timestamp + longest)}"
            + ("" if strong else ": похоже на передачу денег, но связь слабая")
            + (". Других операций у посредников нет" if least else SETTLED_NOTE if settled and strong else ""))
    for step, row in enumerate(chain, 1):
        out.transactions[row.transaction_id].append(Signal("chain", points, f"Звено {step} из {len(chain)} в {text}", strong))
    for previous, row in zip(chain, chain[1:]):
        out.accounts[row.sender_account].append(Signal("transit", points, _passed_on(previous, row), strong))
    out.accounts[chain[0].sender_account].append(Signal(
        "chain_start", min(points, 50), "С этого счёта началась цепочка: владелец может быть пострадавшим"))
    out.accounts[chain[-1].receiver_account].append(Signal(
        "chain_end", max(points - 5, 40), "Последний получатель в цепочке посредников", points >= 75))
    if strong:
        out.schemes.append(Scheme("Цепочка посредников", [r.transaction_id for r in chain],
                                  [chain[0].sender_account] + [r.receiver_account for r in chain], _fork_note(chain, forks)))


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
                    or not RING_SHARE[0] <= row.amount / last.amount <= RING_SHARE[1]):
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
        ids = {row.transaction_id for row in ring}
        friends = (len(ring) == 3 and ring[-1].timestamp - ring[0].timestamp > FRIENDS_RING
                   and all(ctx.settled(account, ids) for account in accounts))
        if friends:
            text += ". Но это три обычных счёта с историей, и прошло больше двух суток: возможно, знакомые занимали друг другу"
        signal = Signal("ring", DOUBT_POINTS if friends else 80, text, not friends)
        used.update(ids)
        for row in ring:
            out.transactions[row.transaction_id].append(signal)
            out.accounts[row.sender_account].append(signal)
        if friends:
            continue
        out.schemes.append(Scheme("Кольцо", [r.transaction_id for r in ring], accounts + accounts[:1]))


def find_split_and_collect(ctx: Context, out: Findings):
    """Свой признак: сумму разделили на части, а потом собрали на одном счёте."""
    for source in ctx.rows:
        if source.amount < SCHEME_MIN_AMOUNT:
            continue
        hub = source.receiver_account
        # Самый ясный случай: тот, кто делил, и все посредники больше ничего не делали. Небольшие суммы делят и честные люди, поэтому их ищем только так
        clear = len(ctx.received[hub]) == 1 and all(part.receiver_account in ctx.passing for part in ctx.sent.get(hub, ()))
        if source.amount < BIG_AMOUNT and not clear:
            continue
        patience = PASSING_WINDOW if clear else SPLIT_EMPTY_WINDOW
        least_part, least_sum = (SPLIT_EMPTY_SHARE,) * 2 if clear else (SPLIT_PART_SHARE[0], 0.7)
        parts = [part for part in ctx.sent_after(hub, source.timestamp, patience)
                 if part.timestamp - source.timestamp <= SPLIT_WINDOW or part.receiver_account in ctx.passing]
        whole = least_sum <= sum(p.amount for p in parts) / source.amount <= 1.05
        collectors = defaultdict(list)
        for part in parts:
            tried = set()  # каждую часть могли переслать нескольким людям: проверяем всех
            wait = patience if part.receiver_account in ctx.passing else SPLIT_WINDOW
            for row in ctx.sent_after(part.receiver_account, part.timestamp, wait, MAX_OPTIONS):
                if least_part <= row.amount / part.amount <= SPLIT_PART_SHARE[1] and row.receiver_account not in tried:
                    tried.add(row.receiver_account)
                    collectors[row.receiver_account].append((part, row))
        taken = set()
        for collector, pairs in sorted(collectors.items(), key=lambda item: -len(item[1])):
            pairs = [(part, row) for part, row in pairs if part.transaction_id not in taken]
            middle = [part.receiver_account for part, _ in pairs]
            if len(set(middle)) < 2 or collector == hub or clear and collector in ctx.shops:
                continue
            # Посторонняя покупка с того же счёта не должна прятать схему, поэтому хватает и суммы собранных частей
            if not whole and not least_sum <= sum(part.amount for part, _ in pairs) / source.amount <= 1.05:
                continue
            taken.update(part.transaction_id for part, _ in pairs)
            text = (f"{money(source.amount)} разделили на {plural(len(pairs), 'часть', 'части', 'частей')} через {hub} "
                    f"и снова собрали на {collector}")
            rows = [source] + [p for p, _ in pairs] + [r for _, r in pairs]
            for row in rows:
                out.transactions[row.transaction_id].append(Signal("split", 80, text, True))
            for account in [hub, *middle, collector]:
                out.accounts[account].append(Signal("split", 80, text, True))
            out.accounts[source.sender_account].append(Signal(
                "chain_start", 50, "С этого счёта ушли деньги, которые потом разделили: "
                "владелец может быть пострадавшим"))
            out.schemes.append(Scheme("Разделили и собрали", [r.transaction_id for r in rows],
                                      [source.sender_account, hub, *middle, collector]))


def _pooled(ctx: Context, window: list, withdrawal) -> bool:
    """Складчина: почти все прислали ровно одну и ту же сумму обычному счёту с историей, и он заплатил картой или на сайте."""
    same = Counter(row.amount for row in window).most_common(1)[0][1]
    return (same >= POOL_SHARE * len(window) and withdrawal.channel in ("card", "web")
            and ctx.settled(withdrawal.sender_account, {row.transaction_id for row in [*window, withdrawal]}))


def find_fan_in(ctx: Context, out: Findings):
    """Много людей прислали деньги на один счёт. Опаснее, если их сразу вывели."""
    for account, incoming in ctx.received.items():
        if account in ctx.shops and not ctx.sent[account]:
            continue
        times, counted, signals, found = [r.timestamp for r in incoming], 0, [], []
        came = sum(r.amount for r in incoming)
        for withdrawal in ctx.sent[account]:
            young = withdrawal.sender_account_age_days < YOUNG_ACCOUNT_DAYS
            sure = young or withdrawal.receiver_account in ctx.empty
            if withdrawal.amount < (SCHEME_MIN_AMOUNT if sure else BIG_AMOUNT):
                continue
            # Деньги, которые уже вывели прошлым переводом, ко второму сбору не относятся
            end = bisect_left(times, withdrawal.timestamp)
            window = incoming[max(counted, bisect_left(times, withdrawal.timestamp - (SURE_FAN_IN_WINDOW if sure else FAN_IN_WINDOW))):end]
            senders = {r.sender_account for r in window}
            total = sum(r.amount for r in window)
            enough = YOUNG_FAN_IN_SENDERS if young else EMPTY_FAN_IN_SENDERS if sure else FAN_IN_SENDERS
            quick = (len(senders) >= QUICK_FAN_IN_SENDERS and total >= BIG_AMOUNT and withdrawal.timestamp - window[-1].timestamp <= QUICK_OUT
                     and QUICK_SHARE[0] <= withdrawal.amount / total <= QUICK_SHARE[1] and total >= QUICK_INCOME * came
                     and not (ctx.settled(account, inside := {r.transaction_id for r in [*window, withdrawal]}) and ctx.settled(withdrawal.receiver_account, inside)))
            if (len(senders) < enough and not quick) or not 0.7 <= withdrawal.amount / total <= 1.05:
                continue
            text = (f"{plural(len(senders), 'отправитель прислал', 'отправителя прислали', 'отправителей прислали')} "
                    f"{money(total)} на {account}, "
                    f"потом {withdrawal.amount / total:.0%} вывели одним переводом")
            found.append((window, withdrawal, senders, total, text))
            counted = end
        # Продавцу платят каждый день. Сбор виден, только если для счёта это не обычное дело
        inside = {r.transaction_id for window, *_ in found for r in window}
        others = [r for r in incoming if r.transaction_id not in inside]
        payers, usual = len({r.sender_account for r in others}), sum(r.amount for r in others)
        for window, withdrawal, senders, total, text in found:
            rows = window + [withdrawal]
            if payers >= REGULAR_PAYERS and usual > total:
                text += ". Этому счёту и в другие дни платят разные люди: возможно, это продавец"
                for row in rows:
                    out.transactions[row.transaction_id].append(Signal("fan_in", 50, text))
                signals.append(Signal("fan_in", 50, text))
                continue
            if _pooled(ctx, window, withdrawal):
                ctx.pooled.add(withdrawal.transaction_id)
                text += ". Но почти все прислали поровну обычному счёту с историей, и он что-то купил: похоже на складчину"
                for row in rows:
                    out.transactions[row.transaction_id].append(Signal("fan_in", DOUBT_POINTS, text))
                signals.append(Signal("fan_in", DOUBT_POINTS, text))
                continue
            if withdrawal.receiver_account in ctx.only_receive:
                # Скинулись на подарок и купили его: человек ещё посмотрит, но это не первая очередь
                text += ". Деньги ушли в магазин: возможно, общая покупка"
                for row in rows:
                    out.transactions[row.transaction_id].append(Signal("fan_in", 50, text))
                signals.append(Signal("fan_in", 50, text))
                continue
            for row in rows:
                out.transactions[row.transaction_id].append(Signal("fan_in", 75, text, True))
            signals.append(Signal("fan_in", 80, text, True))
            out.accounts[withdrawal.receiver_account].append(Signal(
                "fan_in_end", 50, f"Получил деньги, собранные на {account} от многих людей"))
            out.schemes.append(Scheme("Сбор и вывод", [r.transaction_id for r in rows],
                                      [*sorted(senders), account, withdrawal.receiver_account]))
        if not signals:
            signals = find_cash_out_in_parts(ctx, account, incoming, out)
        add_account_series(out, account, signals)
        if not signals:
            find_gathering(account, incoming, out)


def find_cash_out_in_parts(ctx: Context, account, incoming, out: Findings) -> list[Signal]:
    """Собрали от многих и вывели не одним переводом, а частями. Нужен второй факт: счёт новый или части ушли на пустые счета."""
    sent = [r for r in ctx.sent[account] if r.amount >= TRANSIT_MIN_AMOUNT and r.receiver_account not in ctx.shops]
    for first in sent:
        window = [r for r in incoming if timedelta(0) < first.timestamp - r.timestamp <= FAN_IN_WINDOW]
        parts = [r for r in sent if timedelta(0) <= r.timestamp - first.timestamp <= CASH_OUT_WINDOW]
        senders, total, gone = {r.sender_account for r in window}, sum(r.amount for r in window), sum(r.amount for r in parts)
        if (len(parts) < 2 or len(senders) < FAN_IN_SENDERS or gone < BIG_AMOUNT or not 0.7 <= gone / total <= 1.05
                or not (first.sender_account_age_days < YOUNG_ACCOUNT_DAYS or all(r.receiver_account in ctx.empty for r in parts))):
            continue
        text = (f"{plural(len(senders), 'отправитель прислал', 'отправителя прислали', 'отправителей прислали')} {money(total)} на {account}, "
                f"потом {gone / total:.0%} вывели частями: {plural(len(parts), 'перевод', 'перевода', 'переводов')}")
        rows, ends = window + parts, list(dict.fromkeys(r.receiver_account for r in parts))
        for row in rows:
            out.transactions[row.transaction_id].append(Signal("fan_in", 75, text, True))
        for end in ends:
            out.accounts[end].append(Signal("fan_in_end", 50, f"Получил деньги, собранные на {account} от многих людей"))
        out.schemes.append(Scheme("Сбор и вывод", [r.transaction_id for r in rows], [*sorted(senders), account, *ends]))
        return [Signal("fan_in", 80, text, True)]
    return []


def find_gathering(account, incoming, out: Findings):
    """Много входящих за сутки, но деньги не вывели: слабый признак, возможна складчина."""
    signals = []
    for day in crowded(incoming, timedelta(hours=24), "sender_account", GATHERING_SENDERS):
        people = len({r.sender_account for r in day})
        text = (f"{plural(people, 'человек перевёл', 'человека перевели', 'человек перевели')} деньги на "
                f"{account} за {duration(day[0].timestamp, day[-1].timestamp)}. Деньги не вывели: возможно, общий сбор")
        signals.append(Signal("gathering", 40, text))
        for row in day:
            out.transactions[row.transaction_id].append(Signal("gathering", 25, text))
    add_account_series(out, account, signals)


def find_night_series(ctx: Context, out: Findings):
    """Ночью за полчаса деньги ушли нескольким людям. Днём так же выглядит зарплата, поэтому дневные серии не отмечаем."""
    for account, rows in ctx.sent.items():
        signals, half_hour = [], timedelta(minutes=30)
        night = [r for r in rows if r.timestamp.hour < NIGHT_END_HOUR]
        found = crowded(night, half_hour, "receiver_account", NIGHT_RECEIVERS)
        if not found:
            # Трём людям ночью переводят и честно. Поэтому нужен второй факт: все новые, и каждая сумма намного выше обычной.
            # И даже тогда это средний риск: перед поездкой так переводят и родственникам
            seen, odd = set(), []
            for r in rows:
                if r.timestamp.hour < NIGHT_END_HOUR and r.receiver_account not in seen and ctx.ratio.get(r.transaction_id, 0) >= SPREAD_RATIO:
                    odd.append(r)
                seen.add(r.receiver_account)
            found = crowded(odd, half_hour, "receiver_account", NIGHT_NEW_RECEIVERS)
        for series in found:
            first, total = series[0].timestamp, sum(r.amount for r in series)
            few = len({r.receiver_account for r in series}) < NIGHT_RECEIVERS
            to_empty = all(r.receiver_account in ctx.empty for r in series)
            familiar = all(ctx.regular(account, r.receiver_account, first) for r in series)   # взломанным счётом так не платят
            strong = total >= SCHEME_MIN_AMOUNT and (not few or to_empty) and not familiar
            text = (f"Серия из {plural(len(series), 'перевода', 'переводов', 'переводов')} разным получателям ночью "
                    f"{first:%d.%m}, с {first:%H:%M} за {duration(first, series[-1].timestamp)}")
            if few:
                text += ". Все получатели новые, а суммы намного выше обычных" + (". Других операций у них нет" if to_empty else "")
            elif familiar:
                text += ". Этим людям счёт платил и раньше"
            elif not strong:
                text += f". Всего {money(total)}: возможно, друзья делили счёт"
            signal = Signal("night_series", 75 if strong else DOUBT_POINTS if few and not familiar else 40, text, strong)
            signals.append(signal)
            for row in series:
                out.transactions[row.transaction_id].append(signal)
            if strong:
                out.schemes.append(Scheme("Ночная серия", [r.transaction_id for r in series],
                                          [account] + [r.receiver_account for r in series]))
        add_account_series(out, account, signals)


def near_limit(amount: float) -> int | None:
    """Круглый порог, до которого сумме не хватает до 5%."""
    return next((limit for limit in ROUND_LIMITS if SERIES_LIMIT_SHARE * limit <= amount < limit), None)


def find_below_limit(ctx: Context, out: Findings):
    """Несколько сумм чуть ниже круглого порога одному получателю за сутки."""
    pairs = defaultdict(list)
    for row in ctx.rows:
        limit = near_limit(row.amount)
        if limit:
            pairs[row.sender_account, row.receiver_account, limit].append(row)
    for (sender, receiver, limit), rows in pairs.items():
        signals, ends = [], []
        # Две суммы 49 500 ₸ бывают и за честную работу. Если получатель больше ни с кем не связан, это средний риск
        alone = not ctx.sent.get(receiver) and all(r.sender_account == sender for r in ctx.received[receiver])
        for series in crowded(rows, timedelta(hours=24), "transaction_id", EMPTY_RECEIVER_PARTS if alone else SAME_RECEIVER_PARTS):
            spent, total = duration(series[0].timestamp, series[-1].timestamp), sum(r.amount for r in series)
            text = f"{plural(len(series), 'перевод', 'перевода', 'переводов')} чуть ниже {money(limit)} одному получателю за {spent}"
            # Цена 49 900 ₸ в магазине обычна, поэтому несколько таких покупок одной серией обхода не считаем
            # Вместе части это та же «Необычная сумма»: 10 обычных платежей сразу на счёт без других операций
            before = [r.amount for r in ctx.sent[sender] if r.receiver_account != receiver]
            together = alone and len(before) > MIN_HISTORY and total >= UNUSUAL_RATIO * median(before)
            familiar = ctx.regular(sender, receiver, series[0].timestamp)
            strong = receiver not in ctx.only_receive and (len(series) >= SAME_RECEIVER_PARTS or together) and not familiar
            signal = (Signal("below_limit", 75, f"Похоже на дробление: {text}" + (f". Вместе это в {times(total / median(before))} выше обычной суммы" if together else ""), True) if strong
                      else Signal("below_limit", DOUBT_POINTS, f"{text}. Этому получателю счёт платил и раньше") if familiar and receiver not in ctx.only_receive
                      else Signal("below_limit", DOUBT_POINTS, f"{text}. Других операций у получателя нет") if receiver not in ctx.only_receive
                      else Signal("below_limit", 40, f"{text}. Получатель похож на магазин: возможны обычные покупки"))
            for row in series:
                out.transactions[row.transaction_id].append(signal)
            signals.append(signal)
            if strong:
                ends.append(Signal("below_limit_end", 50, f"Получил {money(total)} частями чуть ниже {money(limit)}"))
                out.schemes.append(Scheme("Дробление", [r.transaction_id for r in series], [sender, receiver]))
        add_account_series(out, sender, signals)
        add_account_series(out, receiver, ends)


def find_scatter(ctx: Context, out: Findings):
    """Свой признак: счёт за трое суток раздал деньги нескольким новым людям, и каждая часть намного выше обычной.

    По отдельности такие части почти не выделяются. Части крупнее 100 000 ₸ берём, только если они чуть ниже
    круглого порога или ушли на пустые счета и не одной пачкой: иначе правило отмечало бы зарплату.
    Зарплату не трогаем, если счёт уже платил похожие суммы: сравниваем с его прошлым до раздачи.
    """
    def usual_part(row):
        return row.amount <= BIG_AMOUNT or near_limit(row.amount)

    known = {i for scheme in out.schemes for i in scheme.tx_ids}
    # Пустой счёт: в файле у него только этот один перевод. У друзей и работников обычно есть и другие операции
    empty = {account for account, got in ctx.received.items() if len(got) == 1 and not ctx.sent.get(account)}
    for sender, rows in ctx.sent.items():
        if len(rows) < EMPTY_RECEIVERS + 4:
            continue
        seen, parts = set(), []
        for i, row in enumerate(rows):
            is_new = row.receiver_account not in seen
            seen.add(row.receiver_account)
            if (i >= 4 and is_new and row.amount >= (EMPTY_PART if row.receiver_account in empty else TRANSIT_MIN_AMOUNT) and (usual_part(row) or row.receiver_account in empty)
                    and row.receiver_account not in ctx.shops and row.transaction_id not in known):
                parts.append((i, row))
        # Обычную сумму берём до первой части раздачи, иначе сама раздача её поднимет
        groups, start, given = [], 0, set()
        while start < len(parts):
            index, first = parts[start]
            before = [r.amount for r in rows[:index] if r.transaction_id not in given]
            usual = median(before)
            near = [r for _, r in parts[start:] if r.timestamp - first.timestamp <= SCATTER_WINDOW]
            group = [r for r in near if r.amount >= max(TRANSIT_MIN_AMOUNT, SPREAD_RATIO * usual) and usual_part(r)]
            enough, least = len(group) >= SPREAD_RECEIVERS, BIG_AMOUNT
            to_empty = [r for r in near if r.amount >= EMPTY_RATIO * usual and r.receiver_account in empty]
            pauses = [b.timestamp - a.timestamp for a, b in zip(to_empty, to_empty[1:])]
            if pauses and median(pauses) <= PAYROLL_PAUSE:
                to_empty = [r for r in to_empty if usual_part(r)]
            if len(to_empty) >= max(EMPTY_RECEIVERS, len(group)):
                group, enough, least = to_empty, True, SCHEME_MIN_AMOUNT
            if enough and sum(r.amount for r in group) >= least and first in group:
                # Продолжение в тот же или на следующий день это та же раздача, позже уже новая
                if groups and first.timestamp - groups[-1][-1].timestamp <= timedelta(hours=24):
                    groups[-1].extend(group)
                else:
                    groups.append(group)
                given.update(r.transaction_id for r in group)
                while start < len(parts) and parts[start][1].timestamp <= group[-1].timestamp:
                    start += 1
            else:
                start += 1
        signals = []
        for group in groups:
            signal = Signal("scatter", 75, f"Счёт за {duration(group[0].timestamp, group[-1].timestamp)} раздал {money(sum(r.amount for r in group))} "
                            f"{plural(len(group), 'новому получателю', 'новым получателям', 'новым получателям')} "
                            "частями намного выше обычной суммы. "
                            + ("Других операций у этих счетов в файле нет" if all(r.receiver_account in empty for r in group) else "Проверьте, не зарплата ли это"), True)
            for row in group:
                out.transactions[row.transaction_id].append(signal)
            signals.append(signal)
            out.schemes.append(Scheme("Раздача", [r.transaction_id for r in group], [sender, *(r.receiver_account for r in group)]))
        add_account_series(out, sender, signals or _doubtful_scatter(out, rows, empty, known))


def _doubtful_scatter(out: Findings, rows: list, empty: set, known: set) -> list[Signal]:
    """Каждая часть обычная, но за неделю деньги ушли трём и более новым пустым счетам, и вместе это намного больше обычного.

    Так выглядят и подарки родным в другой банк, поэтому это средний риск, и дела нет.
    Покупки картой и выплаты реже раза в сутки не считаем: так платят магазинам и мастерам.
    """
    parts = [(i, row) for i, row in enumerate(rows) if i >= 4 and row.receiver_account in empty and row.amount >= DOUBT_PART
             and row.channel != "card" and row.transaction_id not in known]
    signals = []
    while parts:
        index, first = parts[0]
        group = [row for _, row in parts if row.timestamp - first.timestamp <= DOUBT_SCATTER_WINDOW]
        total = sum(row.amount for row in group)
        often = len(group) >= EMPTY_RECEIVERS and median(b.timestamp - a.timestamp for a, b in zip(group, group[1:])) <= DOUBT_SCATTER_PAUSE
        if often and total >= 0.99 * max(SCHEME_MIN_AMOUNT, SPREAD_RATIO * median(row.amount for row in rows[:index])):   # 50 000 на шестерых это 6 раз по 8333
            signal = Signal("scatter", DOUBT_POINTS, f"Счёт за {duration(group[0].timestamp, group[-1].timestamp)} отправил {money(total)} "
                            f"{plural(len(group), 'новому получателю', 'новым получателям', 'новым получателям')}. "
                            "Других операций у этих счетов в файле нет. Похоже на раздачу, но так дарят и подарки")
            for row in group:
                out.transactions[row.transaction_id].append(signal)
            signals.append(signal)
            parts = parts[len(group):]
        else:
            parts = parts[1:]
    return signals


def _handovers(ctx: Context) -> dict:
    """{общий счёт: [(пришло посреднику, [ушло от него])]}: посредник получил деньги от другого и за сутки почти все отдал сюда.

    Одну сумму он может передать и частями, поэтому складываем переводы на один и тот же счёт.
    """
    result = defaultdict(list)
    for middle, sent in ctx.sent.items():
        incoming, to = ctx.received.get(middle), defaultdict(list)
        if not incoming:
            continue
        for row in sent:
            if row.amount >= NET_MIN_AMOUNT and row.receiver_account not in ctx.only_receive:
                to[row.receiver_account].append(row)
        for hub, rows in to.items():
            times, used = [row.timestamp for row in rows], set()
            for source in incoming:
                if source.amount < NET_MIN_AMOUNT or source.sender_account == hub:
                    continue
                parts, total = [], 0
                for row in rows[bisect_right(times, source.timestamp):bisect_right(times, source.timestamp + NET_WINDOW)]:
                    if row.transaction_id not in used and total + row.amount <= NET_SHARE[1] * source.amount:
                        parts.append(row)
                        total += row.amount
                if total >= NET_SHARE[0] * source.amount:
                    used.update(row.transaction_id for row in parts)
                    result[hub].append((source, parts))
    return result


def _exits(ctx: Context, account: str, parts: list) -> list:
    """Крупные переводы дальше с общего счёта, пока на него приходили части, и ещё неделю после."""
    least = EXIT_RATIO * median(r.amount for r in parts)
    return [r for r in ctx.sent.get(account, []) if parts[0].timestamp < r.timestamp <= parts[-1].timestamp + EXIT_WINDOW
            and r.amount >= least and r.receiver_account not in ctx.only_receive]


OLD_FRIENDS = ". Но все эти счета давние и с обычными переводами: так бывает у родственников и у фирмы с курьерами"


def _old_friends(ctx: Context, accounts: list, rows: list) -> bool:
    """Все счета старше полугода, и у каждого есть обычная жизнь вне этих переводов."""
    inside = {row.transaction_id for row in rows}
    return all(ctx.settled(account, inside) for account in accounts)


def find_net(ctx: Context, out: Findings):
    """Сеть посредников: несколько счетов неделями передают чужие деньги одному и тому же.

    Каждый перевод по отдельности небольшой, и цепочки из трёх шагов тут нет. Видно это только по повторам.
    """
    known = {i for scheme in out.schemes for i in scheme.tx_ids}
    for hub, pairs in _handovers(ctx).items():
        groups = []
        for pair in sorted((p for p in pairs if not known.intersection(r.transaction_id for r in p[1])), key=lambda p: p[1][0].timestamp):
            if groups and pair[1][0].timestamp - groups[-1][-1][1][-1].timestamp <= NET_PAUSE:
                groups[-1].append(pair)
            else:
                groups.append([pair])
        for group in groups:
            count = Counter(parts[0].sender_account for _, parts in group)
            need = 1 if len(count) > NET_ACCOUNTS else NET_REPEATS
            group = [(source, parts) for source, parts in group if count[parts[0].sender_account] >= need]
            given = sorted((row for _, parts in group for row in parts), key=lambda row: row.timestamp)
            middle = list(dict.fromkeys(row.sender_account for row in given))
            if len(middle) < NET_ACCOUNTS:
                continue
            first, last, total = given[0].timestamp, given[-1].timestamp, sum(row.amount for row in given)
            if total < BIG_AMOUNT or total < NET_INCOME * sum(r.amount for r in ctx.received[hub] if first <= r.timestamp <= last):
                continue
            text = (f"{plural(len(middle), 'счёт', 'счёта', 'счетов')} за {duration(first, last)} передали на {hub} {money(total)}: "
                    "каждый получал деньги и за сутки отправлял почти всё туда же")
            exits = _exits(ctx, hub, given)
            rows = list({r.transaction_id: r for r in [*(source for source, _ in group), *given, *exits]}.values())
            honest = _old_friends(ctx, [hub, *middle], rows)
            signal = Signal("net", DOUBT_POINTS, text + OLD_FRIENDS) if honest else Signal("net", 75, text, True)
            for row in rows:
                out.transactions[row.transaction_id].append(signal)
            for account in [hub, *middle]:
                out.accounts[account].append(signal)
            if honest:
                continue
            sources = dict.fromkeys(source.sender_account for source, _ in group)
            out.schemes.append(Scheme("Сеть посредников", [r.transaction_id for r in rows],
                                      list(dict.fromkeys([hub, *middle, *sources, *(r.receiver_account for r in exits)]))))


def find_pile(ctx: Context, out: Findings):
    """Накопил и вывел: один отправитель много раз присылает похожие суммы, а счёт отдаёт их дальше крупными переводами."""
    known = {i for scheme in out.schemes for i in scheme.tx_ids}
    # Кто платит многим, это фирма или платёжный сервис: её выплаты магазинам и работникам копятся так же
    firms = {sender for sender, rows in ctx.sent.items() if len(rows) >= SHOP_SENDERS and len({r.receiver_account for r in rows}) >= SHOP_SENDERS}
    for account, incoming in ctx.received.items():
        if len(incoming) < PILE_PARTS or len(ctx.sent.get(account, ())) < PILE_EXITS:
            continue
        by_sender = defaultdict(list)
        for row in incoming:
            if row.transaction_id not in known and row.sender_account not in firms:
                by_sender[row.sender_account].append(row)
        for sender, rows in by_sender.items():
            times, start = [r.timestamp for r in rows], 0
            while start + PILE_PARTS <= len(rows):
                near = rows[start:bisect_right(times, times[start] + PILE_WINDOW)]
                usual = median(r.amount for r in near)
                parts = [r for r in near if PILE_ALIKE[0] * usual <= r.amount <= PILE_ALIKE[1] * usual]
                if len(parts) < PILE_PARTS or len(parts) < 0.8 * len(near) or usual < NET_MIN_AMOUNT or parts[0] is not near[0]:
                    start += 1
                    continue
                total, came = sum(r.amount for r in parts), sum(r.amount for r in incoming if parts[0].timestamp <= r.timestamp <= parts[-1].timestamp)
                to = Counter()
                exits = [r for r in _exits(ctx, account, parts) if r.receiver_account != sender]
                for row in exits:
                    to[row.receiver_account] += row.amount
                main = dict(to.most_common(2))   # деньги копили для одного или двух получателей, а не тратили
                exits = [r for r in exits if r.receiver_account in main]
                if len(exits) < PILE_EXITS or total < PILE_MIN or total < 0.5 * came or not PILE_SHARE[0] <= sum(main.values()) / total <= PILE_SHARE[1]:
                    start += 1
                    continue
                text = (f"{sender} {plural(len(parts), 'раз', 'раза', 'раз')} за {duration(parts[0].timestamp, parts[-1].timestamp)} присылал похожие суммы на {account}, "
                        f"всего {money(total)}. Потом {money(sum(main.values()))} ушли крупными переводами: {len(exits)}")
                honest = _old_friends(ctx, [account, *main], parts + exits)
                signal = Signal("pile", DOUBT_POINTS, text + OLD_FRIENDS) if honest else Signal("pile", 75, text, True)
                for row in parts + exits:
                    out.transactions[row.transaction_id].append(signal)
                out.accounts[account].append(signal)
                if not honest:
                    out.schemes.append(Scheme("Накопил и вывел", [r.transaction_id for r in parts + exits], [account, sender, *main]))
                start += len(near)


# ---------- Признаки одной операции ----------

def find_impossible_travel(ctx: Context, out: Findings):
    """Свой признак: карта использована в двух городах быстрее, чем можно доехать или долететь.

    Город сам по себе высокий риск не даёт: нужна ещё сумма выше обычной.
    Отмечаем вторую оплату. Если крупной была первая, а потом заплатил сам владелец, отмечаем первую.
    """
    for account, rows in ctx.sent.items():
        cards = [r for r in rows if r.channel in ("card", "atm") and r.city in CITIES]
        for previous, row in zip(cards, cards[1:]):
            km = distance_km(previous.city, row.city)
            hours = max((row.timestamp - previous.timestamp).total_seconds() / 3600, 1 / 60)
            if km < 100 or hours >= fastest_hours(km):
                continue
            ratio = ctx.ratio.get(row.transaction_id, 0)
            text = (f"Карта: {previous.city}, а через {minutes(row.timestamp - previous.timestamp)} мин "
                    f"уже {row.city} ({km:.0f} км), доехать невозможно")
            growth = row.amount / previous.amount
            strong = ratio >= TRAVEL_RATIO or growth >= TRAVEL_RATIO
            flagged, earlier = row, ctx.ratio.get(previous.transaction_id, 0)
            if not strong and earlier >= TRAVEL_RATIO and growth <= 1 / TRAVEL_RATIO:
                flagged, strong, ratio = previous, True, earlier
            if ratio >= TRAVEL_RATIO:
                text += f"; сумма в {times(ratio)} выше обычной"
            elif strong:
                text += f"; сумма в {times(growth)} больше прошлой оплаты"
            signal = Signal("travel", 75 if strong else 40, text, strong)
            out.transactions[flagged.transaction_id].append(signal)
            out.accounts[account].append(signal)


def _sent_on_at_once(ctx: Context, row) -> bool:
    """Получатель, даже со своей историей, за час отправил почти всё дальше: продавец машины так не делает."""
    return any(TRANSIT_SHARE[0] <= onward.amount / row.amount <= TRANSIT_SHARE[1] and onward.receiver_account not in ctx.shops
               and onward.receiver_account != row.sender_account for onward in ctx.sent_after(row.receiver_account, row.timestamp, TRANSIT_WINDOW))


def find_single_signs(ctx: Context, out: Findings):
    """Необычная сумма новому получателю, ночь, новый счёт."""
    known, in_schemes = set(), {i for scheme in out.schemes for i in scheme.tx_ids}
    for row in ctx.rows:
        signals = []
        pair = (row.sender_account, row.receiver_account)
        # Вернуть деньги тому, кто сам недавно прислал не меньше половины этой суммы, это не перевод незнакомцу
        lent = [r for r in ctx.sent.get(row.receiver_account, []) if r.receiver_account == row.sender_account
                and r.timestamp < row.timestamp and r.amount >= row.amount / 2] if row.amount >= SCHEME_MIN_AMOUNT else []
        is_new = pair not in known and not lent
        known.add(pair)
        ratio = ctx.ratio.get(row.transaction_id, 0)
        is_shop = row.receiver_account in ctx.shops

        if ratio >= 5 and row.amount >= SCHEME_MIN_AMOUNT:
            text = f"Сумма в {times(ratio)} выше обычной для счёта"
            # По двум прошлым суммам обычную видно хуже, поэтому превышение нужно вдвое больше
            enough_history = len(ctx.sent[row.sender_account]) >= 4 or ratio >= 2 * UNUSUAL_RATIO
            # Обычному человеку иногда платят много. Поэтому без второго факта порог выше, и сумма должна намного превышать и самую крупную из прошлых
            biggest = max((r.amount for r in ctx.sent[row.sender_account] if row.timestamp - r.timestamp > timedelta(hours=24)), default=0)
            empty = row.receiver_account in ctx.empty
            odd = ratio >= UNUSUAL_RATIO and (empty or (ratio >= LONE_UNUSUAL_RATIO and row.amount >= ABOVE_BIGGEST * biggest))
            onward = ctx.moved_on(row)
            # Второй факт вместо большего порога: ночь и пустой счёт или получатель, который сразу всё переслал
            quick = onward is not None and ratio >= EMPTY_UNUSUAL_RATIO
            at_night = empty and row.timestamp.hour < NIGHT_END_HOUR and ratio >= EMPTY_UNUSUAL_RATIO
            # Так платят и за машину, и за залог: без второго факта (ночь, схема, деньги ушли дальше) это средний риск
            lone = (odd and not onward and row.timestamp.hour >= NIGHT_END_HOUR and row.transaction_id not in in_schemes
                    and ctx.ordinary(row) and not _sent_on_at_once(ctx, row) and not ctx.cashed_out(row) and not ctx.passed_by(row))
            if is_new and not is_shop and enough_history and (odd or quick or at_night):
                if row.transaction_id in ctx.family:
                    signals.append(Signal("amount", 70, text + ", но деньги целиком прошли через счета с историей: похоже на помощь родственников"))
                elif row.transaction_id in ctx.pooled:
                    signals.append(Signal("amount", 70, text + ", но на эту покупку скинулись: одинаковые суммы пришли перед ней"))
                elif ctx.funded(row) and not (empty or onward):
                    signals.append(Signal("amount", 70, text + ", но эти деньги недавно пришли на счёт: человек мог передать присланное"))
                elif ctx.supported(row) and not (empty or onward):
                    signals.append(Signal("amount", 70, text + ", но человеку постоянно присылают деньги, и платит он из них"))
                elif ctx.shared(row):
                    signals.append(Signal("amount", 70, text + ", но ровно столько же сюда прислали и другие люди: похоже на складчину"))
                elif lone:
                    out.doubts.append(row.transaction_id)
                    signals.append(Signal("amount", 70, text + ", получатель новый, но у него есть и другие операции: так платят и за машину, и за залог"))
                else:
                    text += (f". Получатель через {duration(row.timestamp, onward.timestamp)} отправил дальше {onward.amount / row.amount:.0%}, других операций у него нет" if onward
                             else ", а у получателя нет других операций" if empty else ", получатель новый")
                    signals.append(Signal("amount", 70, text, True))
            else:
                if is_shop:
                    text += ". Получатель похож на магазин: возможна крупная покупка"
                doubt = empty and is_new and not is_shop and enough_history
                signals.append(Signal("amount", 50 if ratio >= UNUSUAL_RATIO or doubt else 30, text + (". Других операций у получателя нет" if doubt else "")))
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


# Порядок важен: медленная цепочка смотрит только на то, что не нашли другие правила. По этим именам
# proof.py выключает правила по одному и проверяет, что без каждого система видит хуже
RULES = {
    "Кольцо": find_rings, "Цепочка посредников": find_chains, "Одиночный транзит": find_transit,
    "Разделили и собрали": find_split_and_collect, "Сбор и вывод": find_fan_in, "Ночная серия": find_night_series,
    "Дробление": find_below_limit, "Раздача": find_scatter,
    "Сеть посредников": find_net, "Накопил и вывел": find_pile,
    "Медленная цепочка": find_slow_chains, "Карта в двух городах": find_impossible_travel, "Необычная сумма": find_single_signs,
}


def soften_victims(out: Findings):
    """Счёт, с которого увели деньги, может принадлежать пострадавшему.

    Крупный перевод, ночную серию или оплату в другом городе мог сделать мошенник, который получил доступ
    к счёту. Поэтому сами операции остаются рискованными, а счёт владельца только за это красным не становится.
    """
    for account, signals in out.accounts.items():
        out.accounts[account] = [replace(s, strong=False) if s.rule in ("amount", "night_series", "travel", "scatter") else s
                                 for s in signals]


def run_rules(df: pd.DataFrame, very_big: float | None = None, without: tuple = ()) -> Findings:
    ctx, findings = Context(df, very_big), Findings()
    for name, rule in RULES.items():
        if name not in without:
            rule(ctx, findings)
    soften_victims(findings)
    return findings
