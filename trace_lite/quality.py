"""Проверка на придуманных данных, где мы сами знаем, что подозрительно.

Параметры схем нарочно шире порогов из rules.py: например, часть серий короче, чем нужно правилу. Иначе система просто нашла бы всё, что сама и описала.
Это не точность на данных жюри, а проверка, что правила работают на новых данных.
"""
import random
from collections import Counter
from datetime import datetime, timedelta

import pandas as pd

from .advice import lives
from .rules import CITIES, Context
from .cases import build_cases
from .scoring import analyze
from .style import FAN, LINE, find_alike

START = datetime(2026, 3, 1)


class World:
    def __init__(self, seed: int):
        self.random = random.Random(seed)
        self.rows, self.labels, self.new_accounts = [], [], 0
        r = self.random
        self.people = {f"P{i:03}": {"usual": r.lognormvariate(9.2, 0.6), "city": r.choice(list(CITIES)),
                                    "age": r.randint(60, 2500)} for i in range(180)}
        self.shops = [f"S{i}" for i in range(8)]

    def person(self):
        return self.random.choice(list(self.people))

    def drop(self):
        """Новый подставной счёт."""
        self.new_accounts += 1
        name = f"N{self.new_accounts:03}"
        self.people[name] = {"usual": 9000, "city": self.random.choice(list(CITIES)),
                             "age": self.random.randint(3, 60)}
        return name

    def stranger(self):
        """Клиент другого банка: в нашем файле он виден один раз."""
        self.new_accounts += 1
        name = f"B{self.new_accounts:03}"
        self.people[name] = {"usual": 9000, "city": self.random.choice(list(CITIES)), "age": 900}
        return name

    def moment(self, first_hour=9, last_hour=21):
        return START + timedelta(days=self.random.randint(0, 27), hours=self.random.randint(first_hour, last_hour),
                                 minutes=self.random.randint(0, 59), seconds=self.random.randint(0, 59))

    def add(self, when, sender, receiver, amount, label="", channel="mobile", city=None):
        info = self.people[sender]
        self.rows.append((when, sender, receiver, max(500, round(amount)), channel, city or info["city"], info["age"]))
        self.labels.append(label)

    # ---------- обычная жизнь ----------
    def normal_life(self):
        r = self.random
        friends = {name: r.sample(list(self.people), 3) for name in self.people}
        for _ in range(900):
            sender = self.person()
            to_shop = r.random() < 0.6
            receiver = r.choice(self.shops) if to_shop else r.choice([f for f in friends[sender] if f != sender])
            when = self.moment(0, 5) if r.random() < 0.03 else self.moment()
            self.add(when, sender, receiver, self.people[sender]["usual"] * r.lognormvariate(0, 0.6),
                     channel=r.choice(["card", "web"]) if to_shop else "mobile")
        for _ in range(2):  # зарплата
            firm, when = self.person(), self.moment(10, 11)
            for worker in r.sample([p for p in self.people if p != firm], 14):
                when += timedelta(minutes=r.randint(1, 4))
                self.add(when, firm, worker, r.randint(150, 400) * 1000, channel="web")
        for _ in range(4):  # крупная покупка в магазине
            self.add(self.moment(), self.person(), r.choice(self.shops), r.randint(300, 2000) * 1000, channel="web")
        friend, when = self.person(), self.moment(10, 12)  # складчина на подарок
        for guest in r.sample([p for p in self.people if p != friend], 9):
            self.add(when + timedelta(minutes=r.randint(0, 400)), guest, friend, 5000)
        for _ in range(2):  # помощь родственнику: честный, но необычный перевод
            sender = self.person()
            self.add(self.moment(), sender, r.choice([p for p in self.people if p != sender]),
                     r.randint(150, 500) * 1000)

    # ---------- подброшенные схемы ----------
    def chain(self, label):
        r, when, amount = self.random, self.moment(), self.random.randint(150, 900) * 1000
        sender = self.person()
        for _ in range(r.randint(3, 6)):
            receiver = self.drop()
            self.add(when, sender, receiver, amount, label)
            sender, amount = receiver, amount * r.uniform(0.75, 0.99)
            when += timedelta(minutes=r.randint(5, 80))

    def ring(self, label):
        r, when, amount = self.random, self.moment(), self.random.randint(100, 500) * 1000
        accounts = r.sample(list(self.people), r.randint(3, 5))
        for sender, receiver in zip(accounts, accounts[1:] + accounts[:1]):
            self.add(when, sender, receiver, amount, label)
            amount *= r.uniform(0.9, 1)
            when += timedelta(minutes=r.randint(30, 1200))

    def split(self, label):
        r, when, amount = self.random, self.moment(), self.random.randint(300, 1000) * 1000
        hub, collector, parts = self.drop(), self.drop(), r.randint(2, 4)
        self.add(when, self.person(), hub, amount, label)
        for _ in range(parts):
            middle, part = self.drop(), amount / parts * r.uniform(0.85, 1)
            sent = when + timedelta(minutes=r.randint(5, 70))
            self.add(sent, hub, middle, part, label)
            self.add(sent + timedelta(minutes=r.randint(10, 150)), middle, collector, part * r.uniform(0.85, 1), label)

    def fan_in(self, label):
        r, start, hub, total = self.random, self.moment(), self.drop(), 0
        hours, people = r.randint(4, 40), r.sample([p for p in self.people if p[0] == "P"], r.randint(4, 12))
        for sender in people:
            amount = r.randint(10, 50) * 1000
            total += amount
            self.add(start + timedelta(minutes=r.randint(0, hours * 60)), sender, hub, amount, label)
        self.add(start + timedelta(hours=hours, minutes=r.randint(10, 240)), hub, self.drop(),
                 total * r.uniform(0.75, 1), label)

    def night(self, label):
        r, when, sender = self.random, self.moment(1, 4), self.person()
        for receiver in r.sample([p for p in self.people if p != sender], r.randint(3, 7)):
            self.add(when, sender, receiver, r.randint(20, 150) * 1000, label)
            when += timedelta(minutes=r.randint(1, 8))

    def below_limit(self, label):
        r, when, sender, receiver = self.random, self.moment(9, 13), self.person(), self.drop()
        limit = r.choice([50_000, 100_000, 200_000])
        for _ in range(r.randint(2, 6)):
            self.add(when, sender, receiver, limit * r.uniform(0.96, 0.999), label)
            when += timedelta(minutes=r.randint(15, 120))

    def travel(self, label):
        r, when, sender = self.random, self.moment(), self.person()
        info = self.people[sender]
        self.add(when, sender, r.choice(self.shops), info["usual"], channel="card")
        other = r.choice([c for c in CITIES if c != info["city"]])
        self.add(when + timedelta(minutes=r.randint(10, 40)), sender, r.choice(self.shops),
                 info["usual"] * r.uniform(1.5, 5), label, "card", other)

    def odd_amount(self, label):
        sender = self.person()
        self.add(self.moment(), sender, self.drop(),
                 max(60_000, self.people[sender]["usual"] * self.random.uniform(6, 40)), label)

    def slow_chain(self, label):
        r, when, amount = self.random, self.moment(), self.random.randint(150, 900) * 1000
        sender = self.person()
        for _ in range(r.randint(3, 5)):
            receiver = self.drop()
            self.add(when, sender, receiver, amount, label)
            sender, amount = receiver, amount * r.uniform(0.8, 0.99)
            when += timedelta(minutes=r.randint(150, 2880))  # до двух суток

    def usual_payments(self, sender, count):
        """Спокойное прошлое счёта, с которым правила сравнивают новые суммы."""
        for number in range(count):
            self.add(START + timedelta(hours=r_hour(number)), sender, self.random.choice(self.shops), self.people[sender]["usual"], channel="card")

    def scatter(self, label):
        r, sender = self.random, self.person()
        self.usual_payments(sender, 5)
        when = self.moment(9, 12) + timedelta(days=7)
        for _ in range(r.randint(3, 8)):
            self.add(when, sender, self.drop(), self.people[sender]["usual"] * r.uniform(4, 9), label)
            when += timedelta(minutes=r.randint(60, 900))

    def net(self, label):
        """Несколько посредников неделями собирают чужие деньги и передают их одному счёту."""
        r, hub, total = self.random, self.drop(), 0
        middle, start = [self.drop() for _ in range(r.randint(4, 6))], self.moment() - timedelta(days=5)
        for _ in range(r.randint(2, 3)):
            for one in middle:
                when, amount = start + timedelta(hours=r.randint(0, 120)), r.randint(20, 120) * 1000
                part = amount * r.uniform(0.72, 0.99)
                total += part
                self.add(when, self.stranger(), one, amount, label)
                self.add(when + timedelta(hours=r.uniform(0.5, 26)), one, hub, part, label)
            start += timedelta(days=6)
        for number in range(2):
            self.add(start + timedelta(days=1, hours=9 * number), hub, self.drop(), total * r.uniform(0.4, 0.49), label)

    def pile(self, label):
        """Один отправитель много раз присылает похожие суммы, потом счёт отдаёт всё крупными переводами."""
        r, sender, account, when, total = self.random, self.person(), self.drop(), self.moment(), 0
        usual = r.randint(45, 110) * 1000
        for _ in range(r.randint(8, 15)):
            amount = usual * r.uniform(0.7, 1.4)
            total += amount
            self.add(when, sender, account, amount, label)
            when += timedelta(hours=r.randint(12, 60))
        for _ in range(r.randint(2, 3)):
            self.add(when, account, self.drop(), total / 3 * r.uniform(0.8, 1.2), label)
            when += timedelta(hours=r.randint(10, 60))

    # ---------- честные случаи, похожие на схемы ----------
    def debt(self, label):
        """Вернул долг или внёс залог: одна крупная сумма новому человеку."""
        sender, friend = self.random.sample([p for p in self.people if p[0] == "P"], 2)
        self.add(self.moment(), sender, friend, self.random.randint(100, 500) * 1000, label)

    def gift(self, label):
        """Скинулись на подарок, один человек купил его в магазине."""
        r = self.random
        host, *guests = r.sample([p for p in self.people if p[0] == "P"], r.randint(7, 11))
        when, total = self.moment(10, 14), 0
        for guest in guests:
            total += 20_000
            self.add(when + timedelta(minutes=r.randint(0, 300)), guest, host, 20_000, label)
        self.add(when + timedelta(hours=r.randint(6, 24)), host, r.choice(self.shops), total * r.uniform(0.85, 1), label, "web")

    def relatives(self, label):
        """Деньги на квартиру прошли через родственников: сын, мама, брат, продавец."""
        r, when, amount = self.random, self.moment(10, 15), self.random.randint(200, 900) * 1000
        family = r.sample([p for p in self.people if p[0] == "P"], 4)
        for sender, receiver in zip(family, family[1:]):
            self.add(when, sender, receiver, amount, label)
            when += timedelta(minutes=r.randint(15, 170))

    def party(self, label):
        """Ночью после праздника разделили счёт: небольшие суммы друзьям."""
        r, when = self.random, self.moment(0, 3)
        sender, *friends = r.sample([p for p in self.people if p[0] == "P"], r.randint(5, 7))
        for friend in friends:
            self.add(when, sender, friend, r.randint(2, 9) * 1000, label)
            when += timedelta(minutes=r.randint(1, 5))

    def shopping(self, label):
        """Несколько покупок по 49 900 ₸ в одном магазине."""
        r, when, sender, shop = self.random, self.moment(10, 15), self.person(), self.random.choice(self.shops)
        for _ in range(r.randint(3, 5)):
            self.add(when, sender, shop, 49_900, label, "card")
            when += timedelta(minutes=r.randint(5, 90))

    def salary(self, label):
        """Зарплата небольшой фирмы: каждый месяц тем же людям днём."""
        r = self.random
        firm, *workers = r.sample([p for p in self.people if p[0] == "P"], 9)
        pay = {worker: r.randint(120, 350) * 1000 for worker in workers}
        for week in (0, 14):
            when = START + timedelta(days=week + r.randint(1, 5), hours=11)
            for worker, amount in pay.items():
                when += timedelta(minutes=r.randint(1, 5))
                self.add(when, firm, worker, amount, label, "web")


    def roommates(self, label):
        """Втроём снимают квартиру: двое или трое прислали долю, один заплатил хозяину."""
        r = self.random
        tenant, owner, *others = r.sample([p for p in self.people if p[0] == "P"], r.randint(4, 5))
        when, part = self.moment(10, 14), r.randint(50, 90) * 1000
        for other in others:
            self.add(when + timedelta(minutes=r.randint(0, 200)), other, tenant, part, label)
        self.add(when + timedelta(hours=r.randint(5, 20)), tenant, owner, part * len(others), label)

    def two_parts(self, label):
        """Заплатил мастеру двумя переводами по 49 500 ₸ в один день."""
        sender, master = self.random.sample([p for p in self.people if p[0] == "P"], 2)
        when = self.moment(9, 12)
        for hours in (0, self.random.randint(2, 8)):
            self.add(when + timedelta(hours=hours), sender, master, 49_500, label)

    def night_trip(self, label):
        """Перед ночным поездом перевёл деньги трём родственникам."""
        r, when = self.random, self.moment(0, 4)
        sender, *family = r.sample([p for p in self.people if p[0] == "P"], 4)
        for one in family:
            self.add(when, sender, one, r.randint(20, 45) * 1000, label)
            when += timedelta(minutes=r.randint(1, 6))

    def family_card(self, label):
        """Вторая карта у родственника в другом городе, покупка обычная."""
        r, when, sender = self.random, self.moment(), self.random.choice([p for p in self.people if p[0] == "P"])
        info = self.people[sender]
        self.add(when, sender, r.choice(self.shops), info["usual"], label, "card")
        self.add(when + timedelta(minutes=r.randint(5, 40)), sender, r.choice(self.shops), info["usual"] * r.uniform(0.4, 1.9),
                 label, "card", r.choice([c for c in CITIES if c != info["city"]]))

    def holiday(self, label):
        """Подарки деньгами перед праздником: родственникам, которым раньше не переводил."""
        r = self.random
        sender, *family = r.sample([p for p in self.people if p[0] == "P"], r.randint(5, 6))
        self.usual_payments(sender, 5)
        when = self.moment(9, 12) + timedelta(days=7)
        for one in family:
            self.add(when, sender, one, self.people[sender]["usual"] * r.uniform(2, 4.5), label)
            when += timedelta(minutes=r.randint(10, 200))

    def rent(self, label):
        """Аренда, ремонт и материалы: три честных платежа подряд, каждый на следующий день."""
        r, when, amount = self.random, self.moment(9, 12), self.random.randint(200, 500) * 1000
        people = r.sample([p for p in self.people if p[0] == "P"], 4)
        for sender, receiver in zip(people, people[1:]):
            self.add(when, sender, receiver, amount, label)
            when, amount = when + timedelta(hours=r.randint(14, 30)), amount * r.uniform(0.6, 0.95)

    def couriers(self, label):
        """Курьеры каждый день принимают оплату от покупателей и вечером сдают выручку своей фирме."""
        r = self.random
        firm, supplier, *people = r.sample([p for p in self.people if p[0] == "P"], 6)
        start, total = self.moment(9, 10), 0
        for day in range(4):
            for one in people:
                taken = [r.randint(8, 30) * 1000 for _ in range(r.randint(2, 5))]
                for number, amount in enumerate(taken):
                    self.add(start + timedelta(days=day, hours=number), self.stranger(), one, amount, label)
                total += sum(taken)
                self.add(start + timedelta(days=day, hours=10), one, firm, sum(taken), label)
        self.add(start + timedelta(days=4), firm, supplier, total * r.uniform(0.5, 0.8), label)

    def student(self, label):
        """Родители каждые два-три дня присылают деньги, студент платит за жильё и учёбу."""
        r, when, total = self.random, self.moment(), 0
        parent, child, owner, school = r.sample([p for p in self.people if p[0] == "P"], 4)
        usual = r.randint(20, 70) * 1000
        for _ in range(r.randint(8, 11)):
            amount = usual * r.uniform(0.7, 1.4)
            total += amount
            self.add(when, parent, child, amount, label)
            when += timedelta(hours=r.randint(40, 70))
        for receiver in (owner, school):
            self.add(when, child, receiver, total * r.uniform(0.3, 0.45), label)
            when += timedelta(hours=r.randint(5, 40))

    # ---------- небольшие суммы: отдельная проверка, в общие числа не входит ----------
    def small_chain(self, label):
        r, when, amount, sender = self.random, self.moment(), self.random.randint(40, 99) * 1000, self.person()
        for _ in range(r.randint(3, 6)):
            receiver = self.drop()
            self.add(when, sender, receiver, amount, label)
            sender, amount = receiver, amount * r.uniform(0.7, 0.99)
            when += timedelta(minutes=r.randint(5, 2880))

    def small_ring(self, label):
        r, when, amount, first = self.random, self.moment(), self.random.randint(40, 99) * 1000, self.person()
        accounts = [first, *(self.drop() for _ in range(r.randint(2, 4)))]
        for sender, receiver in zip(accounts, accounts[1:] + accounts[:1]):
            self.add(when, sender, receiver, amount, label)
            amount *= r.uniform(0.8, 1)
            when += timedelta(minutes=r.randint(5, 2000))

    def small_split(self, label):
        r, when, amount = self.random, self.moment(), self.random.randint(40, 99) * 1000
        hub, collector, parts = self.drop(), self.drop(), r.randint(2, 5)
        self.add(when, self.person(), hub, amount, label)
        for _ in range(parts):
            middle, part = self.drop(), amount / parts * r.uniform(0.7, 1)
            sent = when + timedelta(minutes=r.randint(5, 2000))
            self.add(sent, hub, middle, part, label)
            self.add(sent + timedelta(minutes=r.randint(10, 2000)), middle, collector, part * r.uniform(0.7, 1), label)

    def small_scatter(self, label):
        r, sender, amount, parts = self.random, self.person(), self.random.randint(40, 150) * 1000, self.random.randint(2, 10)
        self.usual_payments(sender, 5)
        when = self.moment(9, 12) + timedelta(days=7)
        for _ in range(parts):
            self.add(when, sender, self.drop(), amount / parts * r.uniform(0.8, 1.2), label)
            when += timedelta(minutes=r.randint(2, 1500))

    def small_change(self, label):
        """Попросил двух знакомых передать мастеру 50-95 тысяч: у всех обычная жизнь."""
        r, when, amount = self.random, self.moment(9, 12), self.random.randint(50, 95) * 1000
        sender, friend, one, two, master = r.sample([p for p in self.people if p[0] == "P"], 5)
        self.add(when, sender, friend, amount, label)
        for middle in (one, two):
            self.add(when + timedelta(minutes=r.randint(10, 60)), friend, middle, amount / 2, label)
            self.add(when + timedelta(minutes=r.randint(70, 170)), middle, master, amount / 2 * r.uniform(0.9, 1), label)

    def small_family(self, label):
        """Семья передаёт 50-95 тысяч друг другу с паузами до двух суток."""
        r, when, amount = self.random, self.moment(9, 12), self.random.randint(50, 95) * 1000
        family = r.sample([p for p in self.people if p[0] == "P"], 4)
        for sender, receiver in zip(family, family[1:]):
            self.add(when, sender, receiver, amount, label)
            when, amount = when + timedelta(hours=r.randint(1, 44)), amount * r.uniform(0.8, 1)

    def far_gifts(self, label):
        """Подарки родным в другие банки: в файле эти счета видны один раз."""
        r, sender = self.random, self.random.choice([p for p in self.people if p[0] == "P"])
        self.usual_payments(sender, 5)
        when = self.moment(9, 12) + timedelta(days=7)
        for _ in range(r.randint(3, 5)):
            self.add(when, sender, self.stranger(), self.people[sender]["usual"] * r.uniform(1, 3.2), label)
            when += timedelta(minutes=r.randint(10, 200))

    def repair(self, label):
        """Неделя ремонта: три-пять мастеров в других банках, каждому по 15-60 тысяч."""
        r, sender = self.random, self.random.choice([p for p in self.people if p[0] == "P"])
        self.usual_payments(sender, 5)
        when = self.moment(9, 12) + timedelta(days=7)
        for _ in range(r.randint(3, 5)):
            self.add(when, sender, self.stranger(), r.randint(15, 60) * 1000, label)
            when += timedelta(hours=r.randint(20, 50))


def r_hour(number: int) -> int:
    return 10 + 30 * number


SCHEMES = {
    "Цепочка посредников": World.chain, "Кольцо": World.ring, "Разделили и собрали": World.split,
    "Сбор и вывод": World.fan_in, "Ночная серия": World.night, "Дробление": World.below_limit,
    "Карта в двух городах": World.travel, "Необычная сумма": World.odd_amount,
    "Медленная цепочка": World.slow_chain, "Раздача": World.scatter,
    "Сеть посредников": World.net, "Накопил и вывел": World.pile,
}
HONEST = {
    "Вернули долг или внесли залог": World.debt, "Скинулись на подарок": World.gift, "Деньги через родственников": World.relatives,
    "Разделили счёт ночью": World.party, "Несколько покупок по 49 900 ₸": World.shopping, "Зарплата": World.salary,
    "Вместе платят за квартиру": World.roommates, "Оплата двумя переводами": World.two_parts, "Ночью трём родственникам": World.night_trip,
    "Вторая карта у родственника": World.family_card, "Подарки к празднику": World.holiday, "Аренда, ремонт, материалы": World.rent,
    "Курьеры сдают выручку": World.couriers, "Родители помогают студенту": World.student,
}

# Новые правила видят и небольшие схемы. Основные числа считаем на прежнем наборе, иначе их не сравнить с прошлыми
SMALL = {"Цепочка посредников": World.small_chain, "Кольцо": World.small_ring, "Разделили и собрали": World.small_split, "Раздача": World.small_scatter}
SMALL_HONEST = {"Знакомые передали мастеру": World.small_change, "Семья передала деньги по цепочке": World.small_family,
                "Подарки родным в другие банки": World.far_gifts, "Оплата мастерам за неделю": World.repair}


def make_world(seed: int, plants: dict = SCHEMES) -> pd.DataFrame:
    """Обычная жизнь и по два случая каждого вида: подозрительные схемы или, с plants=HONEST, честные похожие."""
    world = World(seed)
    world.normal_life()
    for kind, plant in plants.items():
        for number in range(2):
            plant(world, f"{kind}|{number}")
    data = pd.DataFrame(world.rows, columns=["timestamp", "sender_account", "receiver_account", "amount",
                                             "channel", "city", "sender_account_age_days"])
    data["label"] = world.labels
    data = data.sort_values("timestamp", kind="stable").reset_index(drop=True)
    data.insert(0, "transaction_id", [f"X{i:05}" for i in range(len(data))])
    return data


def cases_with_high_risk(data: pd.DataFrame, scores: pd.Series, share: float = 0.5) -> dict:
    """{вид: [нашли, всего]}. Случай найден, если 70+ получила хотя бы половина его операций (для честных любая)."""
    marked = data.assign(high=(scores >= 70).to_numpy())
    result = {}
    for label, part in marked[marked["label"] != ""].groupby("label"):
        line = result.setdefault(label.split("|")[0], [0, 0])
        line[0] += int(part["high"].mean() >= share)
        line[1] += 1
    return result


FRESH = 400  # пороги смотрели на файлах 0-29 и 200-219, поэтому проверяем на других


def check(worlds: int = 20, first: int = FRESH) -> tuple[dict, pd.DataFrame]:
    """Общие числа и таблица по видам схем. Схема найдена, если 70+ получила хотя бы половина её операций.

    Номера файлов начинаются с FRESH: эти файлы для настройки порогов не использовали.
    """
    parts = []
    for seed in range(first, first + worlds):
        data = make_world(seed)
        scored = analyze(data.drop(columns="label")).transactions
        parts.append(data[["transaction_id", "label"]].merge(
            scored[["transaction_id", "risk_score"]], on="transaction_id").assign(seed=seed))
    result = pd.concat(parts)
    result["flag"] = result["risk_score"] >= 70
    planted = result[result["label"] != ""]
    hits, flagged = int(planted["flag"].sum()), int(result["flag"].sum())
    totals = {"operations": len(result), "planted": len(planted), "flagged": flagged, "hits": hits,
              "false": flagged - hits, "precision": hits / flagged, "recall": hits / len(planted)}
    share = planted.groupby(["label", "seed"])["flag"].mean().reset_index()
    share["kind"] = share["label"].str.split("|").str[0]
    share["found"] = share["flag"] >= 0.5
    known = planted.merge(share[["label", "seed", "found"]], on=["label", "seed"])
    totals["missed_in_found"] = int((~known["flag"] & known["found"]).sum())   # пропущены, но сама схема найдена
    table = share.groupby("kind")["found"].agg(["sum", "count"]).reindex(list(SCHEMES)).reset_index()
    table.columns = ["Схема", "Нашли", "Подбросили"]
    return totals, table


def check_honest(worlds: int = 20, first: int = FRESH) -> dict:
    """Сколько честных похожих случаев получили хотя бы одну ложную тревогу: {вид: [тревог, всего]}."""
    result = {kind: [0, 0] for kind in HONEST}
    for seed in range(first, first + worlds):
        data = make_world(seed, HONEST)
        scores = analyze(data.drop(columns="label")).transactions["risk_score"]
        for kind, (wrong, total) in cases_with_high_risk(data, scores, share=1e-9).items():
            result[kind][0] += wrong
            result[kind][1] += total
    return result


CHECKS = 10  # столько проверок успевает сделать аналитик


def short_day(worlds: int = 20, first: int = FRESH) -> dict:
    """Времени только на 10 проверок: первые дела Outflow против самых крупных переводов из таблицы.

    В файлах и схемы, и похожие на них честные переводы. Схему считаем найденной, если проверили хотя бы один её перевод:
    дальше аналитик пройдёт по ней сам. Так таблице даже легче. Деньги схемы это самый крупный её перевод.
    """
    total = {"schemes": 0, "money": 0.0}
    ways = {name: {"checks": 0, "right": 0, "schemes": 0, "money": 0.0} for name in ("cases", "biggest")}
    for seed in range(first, first + worlds):
        data = make_world(seed, {**SCHEMES, **HONEST})
        planted = data[data["label"].str.split("|").str[0].isin(SCHEMES)]
        label, worth = dict(zip(planted["transaction_id"], planted["label"])), planted.groupby("label")["amount"].max()
        total["schemes"] += len(worth)
        total["money"] += float(worth.sum())
        cases = build_cases(analyze(data.drop(columns="label")))[:CHECKS]
        for name, checks in (("cases", [case.tx_ids for case in cases]), ("biggest", [[i] for i in data.nlargest(CHECKS, "amount")["transaction_id"]])):
            hits = [{label[i] for i in ids if i in label} for ids in checks]
            found, way = set().union(*hits), ways[name]
            way["checks"] += len(checks)
            way["right"] += sum(map(bool, hits))
            way["schemes"] += len(found)
            way["money"] += float(worth[sorted(found)].sum())
    return {"checks": CHECKS, **total, **ways}


def check_habits(worlds: int = 20, first: int = FRESH) -> dict:
    """На чём держатся две подсказки в «Делах»: {"types": какие красные дела чаще честные, "pairs" и "same": как часто разные схемы случайно похожи почерком}.

    Вид дела делим надвое: у всех счетов дела есть другие операции (plain) или хотя бы один счёт в файле только ради него.
    """
    types, pairs, same = {}, 0, 0
    for seed in range(first, first + worlds):
        data = make_world(seed, {**SCHEMES, **HONEST})
        label = dict(zip(data["transaction_id"], data["label"]))
        analysis = analyze(data.drop(columns="label"))
        ctx, cases = Context(analysis.transactions), [case for case in build_cases(analysis) if case.risk >= 70]
        planted = {case.key: {label[i] for i in case.tx_ids if label[i].split("|")[0] in SCHEMES} for case in cases}
        for case in cases:
            one = types.setdefault((case.kind, lives(ctx, case)), {"honest": 0, "schemes": 0})
            one["schemes" if planted[case.key] else "honest"] += 1
        alike, count = find_alike(analysis.transactions, cases), Counter(case.kind for case in cases if case.kind in LINE + FAN)
        pairs += sum(number * (number - 1) // 2 for number in count.values())
        same += sum(len(one["cases"]) for one in alike.values()) // 2   # каждая пара названа у обоих дел
    return {"types": [{"kind": kind, "plain": plain, **one} for (kind, plain), one in sorted(types.items())], "pairs": pairs, "same": same}


SMALL_FRESH = 900  # на эти файлы не смотрели, когда подбирали правила для небольших сумм


def check_small(worlds: int = 20, first: int = SMALL_FRESH) -> dict:
    """Схемы от 40 до 150 тысяч и похожие честные переводы: {"schemes" | "honest": {вид: [красные, жёлтые, всего]}}.

    Схема красная, если 70+ у половины её операций, и жёлтая, если у половины хотя бы 40. Честному случаю хватает одной операции.
    """
    result = {}
    for name, plants, share in (("schemes", SMALL, 0.5), ("honest", SMALL_HONEST, 1e-9)):
        table = result.setdefault(name, {kind: [0, 0, 0] for kind in plants})
        for seed in range(first, first + worlds):
            data = make_world(seed, plants)
            risk = analyze(data.drop(columns="label")).transactions["risk_score"].to_numpy()
            for label, part in data.assign(red=risk >= 70, seen=risk >= 40).query("label != ''").groupby("label"):
                line, red, seen = table[label.split("|")[0]], part["red"].mean() >= share, part["seen"].mean() >= share
                line[0] += int(red)
                line[1] += int(seen and not red)
                line[2] += 1
    return result


if __name__ == "__main__":
    totals, table = check()
    print(f"Нашли операций: {totals['recall']:.0%}, верных среди отмеченных: {totals['precision']:.0%}, "
          f"ложных тревог: {totals['false']} из {totals['flagged']}")
    print(table.to_string(index=False))
