"""Подсказка к делу: когда систему можно было бы услышать, где деньги сейчас, что говорит за и против клиента.

Оценку риска здесь не меняем. Это факты из того же файла, которые аналитик иначе собирал бы вручную.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
from collections import Counter
from time import monotonic

import pandas as pd

from .answers import clearing_answers
from .cases import Case
from .rules import NIGHT_END_HOUR, SCHEME_MIN_AMOUNT, YOUNG_ACCOUNT_DAYS, Context, duration, money, run_rules
from .scoring import combine

HIGH = 70
LIVE_SECONDS = 8   # дольше «Эфир» не считаем: у Vercel есть лимит, а в большом файле хватит самых рискованных дел
PAUSE_MINUTES = 120   # на столько банк мог бы придержать переводы со счетов дела, пока аналитик звонит клиенту
LIVED_DAYS = 180   # счёт открыт полгода и больше
LIVED_OPS = 3      # и в файле у него есть своя жизнь: столько операций вне этого дела
LIVED_PEOPLE = 2   # со столькими разными счетами
SERIES = ("Ночная серия", "Дробление", "Раздача")       # деньги уходят частями с одного счёта
ONE_CALL = ("Необычная сумма", "Цепочка посредников")  # здесь честное объяснение бывает чаще всего

ASK = {
    "Цепочка посредников": "Спросите первого отправителя: сам ли он сделал перевод и кто его об этом попросил. Он может быть пострадавшим.",
    "Кольцо": "Спросите первого отправителя, за что он платил и почему деньги вернулись. Попросите договор.",
    "Разделили и собрали": "Спросите первого отправителя, знает ли он получателя. У владельца последнего счёта попросите документы на эти деньги.",
    "Сбор и вывод": "Позвоните двум или трём отправителям и спросите, за что они платили. Если ответы одинаковые и товара нет, это пострадавшие.",
    "Ночная серия": "Позвоните владельцу счёта: он ли делал переводы этой ночью. Если нет, счётом управлял кто-то другой.",
    "Дробление": "Спросите отправителя, почему он платил частями и за что. Попросите чек или договор.",
    "Раздача": "Спросите отправителя, кто эти люди. Для зарплаты попросите список работников.",
    "Сеть посредников": "Спросите владельцев счетов-посредников, за что им пришли деньги и кто попросил отправить их дальше. Часто это люди, которых наняли через интернет.",
    "Накопил и вывел": "Спросите владельца счёта, за что ему столько раз присылали похожие суммы. Попросите договор или чеки.",
    "Карта в двух городах": "Спросите, у кого сейчас карта и есть ли вторая у родственника.",
    "Необычная сумма": "Спросите отправителя, знает ли он получателя лично и кто попросил сделать перевод.",
}


def _outside(ctx: Context, account: str, inside: set) -> list:
    """Операции счёта, которые к делу не относятся."""
    return [row for row in ctx.sent.get(account, []) + ctx.received.get(account, []) if row.transaction_id not in inside]


def age_span(sent: list) -> list[int] | None:
    """Возраст счёта в днях на первом и последнем его переводе. Банк пишет возраст только у отправителя."""
    days = [int(row.sender_account_age_days) for row in sent if row.sender_account_age_days == row.sender_account_age_days]
    return [min(days), max(days)] if days else None


def _lived(ctx: Context, account: str, inside: set) -> bool:
    """У счёта своя обычная жизнь: он не новый и работает не только ради этого дела."""
    rows = _outside(ctx, account, inside)
    people = {row.sender_account if row.receiver_account == account else row.receiver_account for row in rows}
    ages = [row.sender_account_age_days for row in ctx.sent.get(account, [])]
    return len(rows) >= LIVED_OPS and len(people) >= LIVED_PEOPLE and bool(ages) and min(ages) >= LIVED_DAYS


def lives(ctx: Context, case: Case) -> bool:
    """У всех счетов дела в файле есть и другие операции: никого не открыли только ради него."""
    inside = set(case.tx_ids)
    return all(_outside(ctx, account, inside) for account in case.accounts)


def _balance(rows: list, skip: set) -> dict:
    """Сколько денег дела осталось на каждом счёте. Магазины не считаем: там деньги уже потрачены."""
    left = Counter()
    for row in rows:
        left[row.receiver_account] += row.amount
        left[row.sender_account] -= row.amount
    return {account: float(total) for account, total in left.items() if total > 0 and account not in skip}


def money_left(ctx: Context, case: Case, rows: list) -> list[dict]:
    """Деньги дела, которые до конца файла никуда не ушли. Все более поздние траты счёта вычитаем, даже чужие."""
    if case.kind == "Кольцо":
        return []
    inside, result = set(case.tx_ids), []
    for account, got in _balance(rows, ctx.only_receive).items():
        since = min(row.timestamp for row in rows if row.receiver_account == account)
        spent = sum(row.amount for row in ctx.sent.get(account, []) if row.timestamp > since and row.transaction_id not in inside)
        if got > spent:
            result.append({"account": account, "amount": float(got - spent)})
    return sorted(result, key=lambda one: -one["amount"])


def arguments(ctx: Context, case: Case, rows: list) -> tuple[list[str], list[str], bool]:
    """Факты за схему, факты в пользу клиента и отметка, что дело похоже на обычный перевод."""
    inside, first = set(case.tx_ids), rows[0]
    receivers = [a for a in dict.fromkeys(row.receiver_account for row in rows) if a not in ctx.only_receive and a != first.sender_account]
    empty = [a for a in receivers if not _outside(ctx, a, inside)]
    lived = [a for a in receivers if _lived(ctx, a, inside)]
    bad, good = [], []

    if empty:
        bad.append(f"У счёта {empty[0]} в файле нет других операций, будто его открыли только для этих денег." if len(receivers) == 1 else
                   f"Пустые счета: {len(empty)} из {len(receivers)} получателей. Других операций у них в файле нет, будто их открыли только для этих денег.")
    young = {row.sender_account for row in rows if row.sender_account in receivers and row.sender_account_age_days < YOUNG_ACCOUNT_DAYS}
    if young:
        bad.append(f"Новые счета среди посредников: {len(young)}. Им меньше {YOUNG_ACCOUNT_DAYS} дней.")
    before = [row for row in ctx.sent[first.sender_account] if row.transaction_id not in inside]
    cities = Counter(row.city for row in before)
    if len(before) >= 3 and first.city not in cities:
        bad.append(f"{'Оплата сделана' if case.kind == 'Карта в двух городах' else 'Первый перевод сделан'} из города {first.city}, а обычно этот счёт платит из города {cities.most_common(1)[0][0]}. "
                   "На баллы один город не влияет.")
    if first.timestamp.hour < NIGHT_END_HOUR and len(before) >= 3 and not any(row.timestamp.hour < NIGHT_END_HOUR for row in before):
        bad.append("Раньше этот счёт ночью деньги не переводил.")

    if lived:
        good.append(f"{lived[0]} обычный счёт: ему больше полугода, и у него есть другие переводы с разными людьми." if len(receivers) == 1 else
                    f"Обычные счета: {len(lived)} из {len(receivers)} получателей. Им больше полугода, и у них есть другие переводы с разными людьми.")
    friends = [row for row in ctx.sent.get(first.receiver_account, [])
               if row.receiver_account == first.sender_account and row.timestamp < first.timestamp and row.transaction_id not in inside]
    if friends:
        good.append(f"{first.receiver_account} раньше сам присылал деньги этому отправителю ({money(friends[-1].amount)}): возможно, это возврат долга.")
    if len(rows) == 1 and receivers:
        later = [row for row in ctx.sent.get(first.receiver_account, []) if row.timestamp > first.timestamp]
        if not any((row.timestamp - first.timestamp).days < 3 and row.amount >= first.amount / 2 for row in later):
            good.append("За трое суток получатель не переслал эту сумму дальше, а украденные деньги обычно уходят быстро.")
    calm = case.kind in ONE_CALL and bool(receivers) and len(lived) == len(receivers) and not bad and first.timestamp.hour >= NIGHT_END_HOUR
    return bad, good, calm


def look_back(df, ctx: Context, cases: list[Case]) -> dict:
    """Итог по всем делам файла: сколько схем можно было прервать до последнего перевода."""
    many = [case for case in cases if len(case.tx_ids) > 1]
    signals = [first_signal(df, ctx, case) for case in many]
    return {"schemes": len(many), "early": sum(s["early"] for s in signals), "first": sum(s["step"] == 1 for s in signals)}


def _near(df, accounts: set):
    """Операции счетов и всех, с кем они связаны. Остальные операции файла на оценку этих счетов не влияют."""
    touch = df["sender_account"].isin(accounts) | df["receiver_account"].isin(accounts)
    near = set(df.loc[touch, "sender_account"]) | set(df.loc[touch, "receiver_account"])
    return df[df["sender_account"].isin(near) | df["receiver_account"].isin(near)].reset_index(drop=True)


def live(df, ctx: Context, cases: list[Case]) -> dict:
    """Весь файл по порядку времени: когда пришёл бы каждый сигнал и какие тревоги потом оказались бы лишними."""
    until, signals, late, complete = monotonic() + LIVE_SECONDS, [], 0, True
    cases = [case for case in cases if case.risk >= HIGH]   # жёлтые дела сигналом не считаем
    for case in cases:   # сверху самый высокий риск
        if monotonic() > until:
            complete = False
            break
        signal = first_signal(df, ctx, case)
        if signal["time"]:
            signals.append({"key": case.key, "kind": case.kind, "risk": case.risk, "amount": float(case.amount), "account": case.accounts[0], "ask": ASK[case.kind], **signal})
        else:
            late += 1
    # Крупный перевод, который в тот день выглядел опасным, а по всему файлу нет: например, магазин был ещё незнаком
    doubtful = [row for row in df.itertuples(index=False) if row.risk_score < HIGH and row.amount >= SCHEME_MIN_AMOUNT]
    extra = []
    for row in doubtful:
        if monotonic() > until:
            complete = False
            break
        part = _near(df[df["timestamp"] <= row.timestamp], {row.sender_account, row.receiver_account})
        score, reasons = combine(run_rules(part, ctx.very_big).transactions.get(row.transaction_id, []))
        if score >= HIGH:
            extra.append({"tx": row.transaction_id, "time": row.timestamp.isoformat(), "amount": float(row.amount), "account": row.sender_account, "hold": [row.receiver_account],
                          "text": f"{reasons[0]}. Позже по файлу стало видно, что {'риск средний' if row.risk_score >= 40 else 'тревога лишняя'}."})
    result = {"signals": sorted(signals, key=lambda one: one["time"]), "extra": extra, "late": late, "complete": complete}
    return {**result, "pause": pause_price(df, cases, signals, extra)} if complete else result


def pause_price(df, cases: list[Case], signals: list[dict], extra: list[dict]) -> dict:
    """Чего стоила бы пауза: сколько обычных переводов ждали бы, если после каждого сигнала, даже лишнего, придержать счета с деньгами."""
    inside, waited = {i for case in cases for i in case.tx_ids}, set()
    for one in signals + extra:
        since = pd.Timestamp(one["time"])
        held = df["sender_account"].isin(one["hold"]) & (df["timestamp"] > since) & (df["timestamp"] <= since + pd.Timedelta(minutes=PAUSE_MINUTES))
        waited |= set(df.loc[held, "transaction_id"]) - inside
    return {"minutes": PAUSE_MINUTES, "accounts": len({account for one in signals + extra for account in one["hold"]}), "transfers": len(waited), "amount": float(df.loc[df["transaction_id"].isin(waited), "amount"].sum())}


def _stoppable(case: Case, rows: list, number: int, skip: set) -> float:
    """Сколько денег дела можно остановить, когда прошли первые number переводов."""
    return float(sum(row.amount for row in rows[number:]) if case.kind in SERIES else sum(_balance(rows[:number], skip).values()))


def _after(case: Case, rows: list, number: int, skip: set) -> list[list]:
    """Как тает сумма, если банк отвечает на сигнал не сразу: [секунды после сигнала, сколько ещё можно остановить].

    После последнего перевода считаем ноль. Пришли новые деньги, а банк ещё молчит: это не заслуга сигнала, сумма не растёт.
    """
    if number >= len(rows):
        return []
    start, best, steps = rows[number - 1].timestamp, _stoppable(case, rows, number, skip), []
    steps.append([0, best])
    for done in range(number + 1, len(rows) + 1):
        best = min(best, _stoppable(case, rows, done, skip)) if done < len(rows) else 0.0
        steps.append([(rows[done - 1].timestamp - start).total_seconds(), best])
    return steps


def first_signal(df, ctx: Context, case: Case) -> dict:
    """Проигрываем файл заново: после какого перевода система впервые дала бы 70 баллов, если бы работала в тот день.

    Правила видят только операции до этого момента, будущего они не знают. Берём счета дела и всех, с кем они
    связаны: остальные операции на это дело не влияют, а большой файл так считается быстро.
    """
    part = _near(df, set(case.accounts))
    places = part.index[part["transaction_id"].isin(case.tx_ids)]
    rows = [row for row in part.itertuples(index=False) if row.transaction_id in set(case.tx_ids)]
    for number, place in enumerate(places, 1):
        findings = run_rules(part.iloc[:place + 1], ctx.very_big)
        if any(combine(findings.transactions.get(i, []))[0] >= HIGH for i in case.tx_ids):
            break
    else:
        if case.risk < HIGH:
            return {"step": 0, "steps": len(rows), "time": None, "early": False, "saved": 0.0, "text": "Срочного сигнала нет: риск средний. Такое дело проверяют после красных."}
        if case.kind == "Карта в двух городах":
            return {"step": 0, "steps": len(rows), "time": None, "early": False, "saved": 0.0,
                    "text": "Сигнал пришёл бы после следующей оплаты, когда карта сработала в другом городе."}
        return {"step": 0, "steps": len(rows), "time": None, "early": False, "saved": 0.0,
                "text": "В тот день сигнала не было бы: истории счёта ещё не хватало, и система увидела это только по всему файлу."}
    now, later = rows[number - 1], rows[number:]
    held = _balance(rows[:number], ctx.only_receive)
    # У серии считаем только то, что ещё не ушло. В цепочке одни и те же деньги идут дальше, поэтому берём остаток на счетах
    saved = _stoppable(case, rows, number, ctx.only_receive)
    where = max(held, key=held.get) if held else ""
    count = f"после {number}-го перевода из {len(rows)}"
    if later:
        wait = duration(now.timestamp, later[0].timestamp)
        text = (f"Сигнал пришёл бы {count}, следующий был через {wait}. "
                + (f"Можно было успеть остановить ещё {money(saved)}." if case.kind in SERIES
                   else f"В этот момент {money(saved)} ещё лежали на {'счёте ' + where if len(held) == 1 else 'счетах посредников'}."))
    elif len(rows) == 1:
        text = "Сигнал пришёл бы сразу после этой операции."
    else:
        text = f"Сигнал пришёл бы только после последнего перевода, их было {len(rows)}. Раньше фактов не хватало."
    return {"step": number, "steps": len(rows), "time": now.timestamp.isoformat(), "early": bool(later),
            "saved": float(saved) if later else 0.0, "text": text, "left": _after(case, rows, number, ctx.only_receive),
            "hold": [now.sender_account] if case.kind in SERIES else sorted(held)}   # где в этот момент лежат деньги дела


def what_clears(df, ctx: Context, case: Case) -> list[dict]:
    """Какие ответы клиента опустят дело ниже 70 баллов, если подтвердятся."""
    return clearing_answers(_near(df, set(case.accounts)), ctx, case)


def advise(ctx: Context, case: Case) -> dict:
    inside = set(case.tx_ids)
    rows = [row for row in ctx.rows if row.transaction_id in inside]
    bad, good, calm = arguments(ctx, case, rows)
    receivers = [a for a in dict.fromkeys(row.receiver_account for row in rows) if a not in ctx.only_receive and a != rows[0].sender_account]
    return {"left": money_left(ctx, case, rows), "bad": bad, "good": good, "calm": calm, "ask": ASK[case.kind],
            "first": rows[0].sender_account, "lived": [a for a in receivers if _lived(ctx, a, inside)],   # имена для ИИ, чтобы он не гадал, о ком речь
            # По этим трём спискам сверяем ответ ИИ: у кого есть другие операции, у кого нет и сколько дней счёту
            "busy": [a for a in case.accounts if _outside(ctx, a, inside)], "empty": [a for a in case.accounts if not _outside(ctx, a, inside)],
            "ages": {a: age_span(ctx.sent.get(a, [])) for a in case.accounts}}


def advice_lines(advice: dict, risk: int = HIGH) -> list[str]:
    """Те же факты строками для PDF по делу. Ответ помог, если красное дело перестало быть красным, а у жёлтого баллов стало меньше."""
    left = advice["left"]
    lines = [advice["signal"]["text"]]
    if left:
        lines.append("Деньги по файлу ещё на счетах: " + ", ".join(f"{one['account']} {money(one['amount'])}" for one in left[:3])
                     + ". Это не остаток в банке, его нужно проверить.")
    lines += [f"Настораживает: {text}" for text in advice["bad"]] + [f"В пользу клиента: {text}" for text in advice["good"]]
    lines.append(f"Что спросить: {advice['ask']}")
    return lines + [f"Если подтвердится, станет {one['score']} баллов: {one['text']}. Документ: {one['paper']}" for one in advice["answers"] if one["score"] < min(HIGH, risk)]
