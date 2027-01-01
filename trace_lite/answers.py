"""Какой ответ клиента снимет подозрение.

Берём дело, добавляем в данные один факт, который клиент мог бы подтвердить документом, и заново запускаем правила.
Баллы самого дела не меняются: аналитик видит, что стоит спросить и какая бумага действительно что-то изменит.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
from datetime import timedelta

import pandas as pd

from .cases import Case
from .rules import SHOP_SENDERS, Context, run_rules
from .scoring import combine

LIFE = 9_000        # сумма обычного платежа в добавленной истории
OLD_ACCOUNT = 900   # возраст счёта с давней историей, дней
MONTHS = (30, 60, 90)

REGULAR = ("Отправитель каждый месяц платит этим получателям такие же суммы", "Выписка отправителя за три месяца")
SHOP = ("Последний получатель это магазин или фирма, ему платят многие", "Чек или договор с этой фирмой")
SELLER = ("Владелец счёта продавец, разные люди платят ему каждый день", "Выписка счёта за прошлые месяцы")
RELATIVES = ("Счета посередине давние, у владельцев есть обычные переводы", "Выписки этих счетов за полгода")
KNOWN_PERSON = ("У получателя давний счёт с обычными переводами", "Выписка счёта получателя за полгода")
GOT_MONEY = ("Деньги на этот платёж прислали накануне", "Выписка отправителя за прошлые сутки")
RECEIPT = "Чек или договор на этот перевод"
SECOND_CARD = ("В другом городе второй картой платил родственник", "Данные о второй карте к этому счёту")
PAYER_FIRM = ("Отправитель это фирма, она платит многим людям", "Договор с фирмой или её реквизиты")


class _Story:
    """Копия данных, в которую можно добавить одно объяснение."""

    def __init__(self, part: pd.DataFrame, rows: list):
        self.part, self.rows, self.extra, self.gone, self.old = part, rows, [], set(), set()

    def add(self, when, sender, receiver, amount, like, age=None):
        self.extra.append({**like._asdict(), "transaction_id": f"~{len(self.extra)}", "timestamp": when, "sender_account": sender,
                           "receiver_account": receiver, "amount": amount, "channel": "mobile", "sender_account_age_days": OLD_ACCOUNT if age is None else age})

    def regular(self, rows):
        for row in rows:
            for days in MONTHS:
                self.add((row.timestamp - timedelta(days=days)).replace(hour=14), row.sender_account, row.receiver_account, row.amount, row, row.sender_account_age_days)

    def shop(self, account, like):
        """Много разных покупателей в прошлые дни, каждый платит немного."""
        for number in range(2 * SHOP_SENDERS):
            self.add(like.timestamp.replace(hour=13) - timedelta(days=3 + number), f"~покупатель {number}", account, like.amount / 2, like)

    def payer(self, account, like):
        for number in range(SHOP_SENDERS):
            self.add(like.timestamp.replace(hour=13) - timedelta(days=3 + number), account, f"~получатель {number}", like.amount, like)

    def history(self, accounts, like):
        for account in accounts:
            self.old.add(account)
            for number in range(4):
                day = like.timestamp.replace(hour=12) - timedelta(days=20 + 7 * number)
                self.add(day, account, f"~знакомый {number}", LIFE, like)
                self.add(day, f"~знакомый {number}", account, LIFE, like)

    def score(self, tx_ids, very_big) -> int:
        """Самый высокий балл операций дела, если объяснение правда."""
        part = self.part[~self.part["transaction_id"].isin(self.gone)]
        if self.extra:
            part = pd.concat([part, pd.DataFrame(self.extra)[list(part.columns)]])
        if self.old:
            part = part.assign(sender_account_age_days=part["sender_account_age_days"].mask(part["sender_account"].isin(self.old), OLD_ACCOUNT))
        found = run_rules(part.sort_values("timestamp", kind="stable").reset_index(drop=True), very_big).transactions
        return max((combine(found.get(i, []))[0] for i in tx_ids if i not in self.gone), default=0)


def _options(ctx: Context, case: Case, rows: list) -> list:
    """(объяснение, документ), что оно меняет в данных. Порядок: что проще спросить, то раньше."""
    first, last, biggest = rows[0], rows[-1], max(rows, key=lambda row: row.amount)
    senders, receivers = {row.sender_account for row in rows}, {row.receiver_account for row in rows}
    middle = sorted((senders & receivers) - ({first.sender_account} if case.kind == "Кольцо" else set()))
    lasting = all(row.sender_account_age_days >= MONTHS[-1] for row in rows if row.sender_account == first.sender_account)
    regular = [(REGULAR, lambda s: s.regular(rows))] if lasting else []
    shop = [(SHOP, lambda s: s.shop(last.receiver_account, last))] if last.receiver_account not in ctx.sent else []
    relatives = [(RELATIVES, lambda s: s.history(middle, first))] if middle else []
    # Отдельная покупка: в цепочке проверяем звено посередине, в кольце последнее, в остальных делах самое крупное
    alone = rows[len(rows) // 2] if case.kind == "Цепочка посредников" else last if case.kind == "Кольцо" else biggest
    separate = [((f"Перевод {alone.transaction_id} это отдельная оплата, с остальными он не связан", RECEIPT), lambda s: s.gone.add(alone.transaction_id))]
    hub = case.accounts[0]
    if case.kind in ("Цепочка посредников", "Кольцо", "Разделили и собрали"):
        return [*relatives, *(shop if case.kind != "Кольцо" else []), *separate]
    if case.kind in ("Сбор и вывод", "Сеть посредников"):
        return [(SELLER, lambda s: s.shop(hub, biggest)), *shop, *([] if case.kind == "Сбор и вывод" else relatives)]
    if case.kind == "Накопил и вывел":
        return [(PAYER_FIRM, lambda s: s.payer(case.accounts[1], first)), (SELLER, lambda s: s.shop(hub, biggest)), *shop]
    if case.kind in ("Ночная серия", "Раздача"):
        return [*regular, (KNOWN_PERSON, lambda s: s.history(sorted(receivers), first))]
    if case.kind == "Дробление":
        return [*shop, *regular, (KNOWN_PERSON, lambda s: s.history(sorted(receivers), first))]
    if case.kind == "Карта в двух городах":
        near = {row.transaction_id for row in ctx.sent[first.sender_account] if row.city != first.city and abs(row.timestamp - first.timestamp) <= timedelta(days=1)}
        return [(SECOND_CARD, lambda s: s.gone.update(near)), *regular]
    return [*regular, *([(GOT_MONEY, lambda s: s.add(first.timestamp - timedelta(hours=20), "~близкий", first.sender_account, first.amount, first))]), *shop,
            (KNOWN_PERSON, lambda s: s.history([first.receiver_account], first))]


def clearing_answers(part: pd.DataFrame, ctx: Context, case: Case) -> list[dict]:
    """part: операции счетов дела и всех, с кем они связаны. Сначала ответы, которые опускают дело ниже 70."""
    inside = set(case.tx_ids)
    rows = [row for row in part.itertuples(index=False) if row.transaction_id in inside]
    result = []
    for (text, paper), change in _options(ctx, case, rows):
        story = _Story(part, rows)
        change(story)
        result.append({"text": text, "paper": paper, "score": story.score(case.tx_ids, ctx.very_big)})
    return sorted(result, key=lambda one: one["score"])
