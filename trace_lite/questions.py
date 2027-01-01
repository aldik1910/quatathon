"""Готовый текст, который аналитик отправит клиенту: что уточнить по его переводам.

Текст собирают правила, без ИИ. В нём только операции самого клиента: ни баллов, ни названия схемы, ни чужих переводов.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
from .cases import Case
from .rules import Context, money

MAX_PEOPLE = 3   # скольким отправителям или посредникам готовим текст: аналитик всё равно звонит двум или трём

OWN, OWN_MANY = "Вы сами сделали этот перевод?", "Вы сами сделали эти переводы?"
KNOW = "Знаете ли вы получателя лично?"
ASKED = "Просил ли вас кто-нибудь сделать этот перевод?"
WHY, WHY_MANY = "За что был этот перевод?", "За что были эти переводы?"
WHO = "Кому вы отправляли деньги?"
PAPER = "Есть ли у вас чек или договор?"
GOT = "За что вам пришли эти деньги?"
SENT_ON = "Кому и за что вы отправили деньги дальше?"
TOLD = "Просил ли вас кто-нибудь отправить деньги дальше?"
BACK = "Почему деньги потом вернулись на ваш счёт?"
PARTS = "Почему вы платили частями, а не одной суммой?"
PHONE = "Были ли телефон и карта в это время у вас?"
STAFF = "Если это зарплата, есть ли список работников?"
CARD = "Вы сами платили этой картой?"
CARD_NOW = "У кого сейчас находится карта?"
SECOND_CARD = "Есть ли вторая карта к этому счёту, например у родственника?"


def _when(rows: list) -> str:
    first, last = rows[0].timestamp, rows[-1].timestamp
    if len(rows) == 1:
        return f"{first:%d.%m.%Y} в {first:%H:%M}"
    if first.date() == last.date():
        return f"{first:%d.%m.%Y} с {first:%H:%M} до {last:%H:%M}"
    return f"с {first:%d.%m.%Y} по {last:%d.%m.%Y}"


def _facts(account: str, rows: list, by_card: bool) -> list[str]:
    """Операции дела, которые клиент видит и сам: что ушло с его счёта и что на него пришло."""
    lines = []
    sent, got = [row for row in rows if row.sender_account == account], [row for row in rows if row.receiver_account == account]
    if by_card and sent:
        return [f"По вашей карте {_when(sent[:1])} прошла оплата на {money(sent[0].amount)}, город {sent[0].city}."]
    if len(sent) == 1:
        lines.append(f"С вашего счёта {_when(sent)} ушёл перевод на {money(sent[0].amount)}, получатель {sent[0].receiver_account}.")
    elif sent:
        lines.append(f"С вашего счёта {_when(sent)} ушли переводы: {len(sent)}, всего {money(sum(row.amount for row in sent))}.")
    if len(got) == 1:
        lines.append(f"На ваш счёт {_when(got)} пришёл перевод на {money(got[0].amount)}, отправитель {got[0].sender_account}.")
    elif got:
        lines.append(f"На ваш счёт {_when(got)} пришли переводы: {len(got)}, всего {money(sum(row.amount for row in got))}.")
    return lines if not sent or not got or sent[0].timestamp <= got[0].timestamp else lines[::-1]   # по порядку времени


def _people(case: Case, rows: list) -> list[tuple[str, str, list[str]]]:
    """Кого спрашиваем в этой схеме: роль, счёт и вопросы. Порядок как в подсказке «Что спросить»."""
    first, last, hub = rows[0].sender_account, rows[-1].receiver_account, case.accounts[0]
    one = [OWN, WHY, KNOW, ASKED]
    if case.kind == "Кольцо":
        return [("Отправитель", first, [OWN, WHY, BACK, PAPER])]
    if case.kind == "Разделили и собрали":
        return [("Отправитель", first, one), ("Получатель", last, [GOT, PAPER])]
    if case.kind == "Сбор и вывод":
        given = sorted((row for row in rows if row.receiver_account == hub), key=lambda row: -row.amount)
        payers = [a for a in dict.fromkeys(row.sender_account for row in given) if a != hub][:MAX_PEOPLE]
        return [*(("Отправитель", a, [OWN, WHY, KNOW, ASKED, PAPER]) for a in payers), ("Получатель", hub, [GOT, SENT_ON, PAPER])]
    if case.kind == "Сеть посредников":
        given = sorted((row for row in rows if row.receiver_account == hub), key=lambda row: -row.amount)
        return [("Посредник", a, [GOT, SENT_ON, TOLD]) for a in list(dict.fromkeys(row.sender_account for row in given))[:MAX_PEOPLE]]
    if case.kind == "Накопил и вывел":
        return [("Получатель", hub, [GOT, SENT_ON, PAPER])]
    if case.kind == "Ночная серия":
        return [("Отправитель", first, [OWN_MANY, PHONE, WHO, WHY_MANY])]
    if case.kind == "Дробление":
        return [("Отправитель", first, [OWN_MANY, WHY_MANY, PARTS, PAPER])]
    if case.kind == "Раздача":
        return [("Отправитель", first, [OWN_MANY, WHO, WHY_MANY, STAFF])]
    if case.kind == "Карта в двух городах":
        return [("Владелец карты", first, [CARD, CARD_NOW, SECOND_CARD])]
    return [("Отправитель", first, one)]


def client_questions(ctx: Context, case: Case) -> list[dict]:
    """Тексты к делу. Слово «Посредник» видит только аналитик на кнопке, в самом письме его нет."""
    inside = set(case.tx_ids)
    rows = [row for row in ctx.rows if row.transaction_id in inside]
    result = []
    for role, account, asked in _people(case, rows):
        mine = [row for row in rows if account in (row.sender_account, row.receiver_account)]
        many = sum(row.sender_account == account for row in mine) > 1
        swap = {OWN: OWN_MANY, WHY: WHY_MANY} if many else {}
        result.append({"role": role, "account": account, "facts": _facts(account, mine, case.kind == "Карта в двух городах"),
                       "ask": [swap.get(text, text) for text in asked]})
    return result
