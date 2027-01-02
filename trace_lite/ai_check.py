"""Проверяем самого ИИ: верны ли его справки, понимает ли он вопросы и ловит ли программа его ошибки.

Запуск: python -m trace_lite.ai_check. Пишет data/ai_check.json, страница «Проверка» показывает его.
Без ключа Gemini считаются первые две части: пойманные ошибки и вопросы, которые понимает сама программа.
С ключом ещё и настоящие ответы модели. Ключ вводится при запуске, на экране не виден и никуда не записывается.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import hashlib
import json
import logging
import os
import re
import sys
import time
from datetime import date, timedelta
from getpass import getpass
from pathlib import Path

from . import assistant, search
from .advice import advise
from .cases import build_cases
from .loader import load_csv
from .rules import Context, money, plural
from .scoring import analyze

ROOT = Path(__file__).parent.parent
FILE = ROOT / "data" / "ai_check.json"
ROUND = 4           # поменяли разбор вопросов или список схем: увеличьте, и все вопросы к ИИ зададутся заново, а прошлый счёт останется в истории
PAUSE = 7           # секунд между запросами: у бесплатного ключа есть лимит в минуту
GROUPS = ((70, 101, 20), (40, 70, 5), (0, 40, 5))   # сколько счетов берём с высоким, средним и низким риском
TIMES = re.compile(r"в (\d+) раз")


# ---------- Ошибки, которые мы вписываем сами ----------

def lessons(facts: dict, lang: str = "ru") -> list[dict]:
    """Верные предложения об операции счёта и те же предложения с одной ошибкой. Вердикт даёт настоящая проверка ответов ИИ.

    Берём самую рискованную операцию. Если для какой-то ошибки нет материала, например у счёта одна операция, её пропускаем.
    """
    rows = sorted(facts["rows"], key=lambda row: -row.risk_score)
    if not rows:
        return []
    row, text = rows[0], "; ".join(rows[0].reasons)
    codes = assistant.Codes()
    message = assistant._facts(facts, codes)
    about = f"Операция {row.transaction_id} на {money(row.amount)}, отправитель {row.sender_account}, получатель {row.receiver_account}."
    sent = f"В операции {row.transaction_id} {row.sender_account} отправил {money(row.amount)} на счёт {row.receiver_account}."
    sides = f"В операции {row.transaction_id} {row.receiver_account} отправил {money(row.amount)} на счёт {row.sender_account}."
    if lang == "kk":   # в казахском у нас одна форма: стороны видны по окончаниям
        about = sent = f"{row.transaction_id} операциясында {row.sender_account} шотынан {row.receiver_account} шотына {money(row.amount)} жіберілді."
        sides = f"{row.transaction_id} операциясында {row.receiver_account} шотынан {row.sender_account} шотына {money(row.amount)} жіберілді."
    other = next((one for one in rows if money(one.amount) not in message_about(facts, row)), None)
    stranger = next((one.receiver_account for one in rows if one.receiver_account not in (row.sender_account, row.receiver_account)), None)
    invented = money(row.amount * 10 + 7000)
    made = [("Сумма из головы", about, about.replace(money(row.amount), invented), money(row.amount), invented)]
    if other:
        made += [("Сумма другой операции", phrase, phrase.replace(money(row.amount), money(other.amount)), money(row.amount), money(other.amount)) for phrase in dict.fromkeys((about, sent))]
    if stranger:
        made += [("Чужой получатель", phrase, phrase.replace(row.receiver_account, stranger), row.receiver_account, stranger) for phrase in dict.fromkeys((about, sent))]
    first, last = facts["periods"]["all"]
    later = first + timedelta(days=1)
    if (last - first).days > 1 and not any(f"{day:%d.%m}" == f"{later:%d.%m}" for day, _ in facts["periods"].values()):
        said, wrong = (f"{day:%d.%m.%Y} мен {last:%d.%m.%Y} аралығында" if lang == "kk" else f"с {day:%d.%m.%Y} по {last:%d.%m.%Y}" for day in (first, later))
        when = (f"{facts['account']} шотының аударымдары {said} болды, ең маңыздысы {row.transaction_id}." if lang == "kk"
                else f"Переводы счёта {facts['account']} прошли {said}, главный из них {row.transaction_id}.")
        made.append(("Неверный период", when, when.replace(said, wrong), said, wrong))
    kind = next((case.kind for case in facts["cases"] if row.transaction_id in case.tx_ids and case.kind in assistant.SCHEMES), None)
    if kind:
        foreign = next(name for name, (_, _, known) in assistant.SCHEMES.items() if not re.search(known, message, re.IGNORECASE))
        right, wrong = (f"«{assistant.SCHEMES[name][0] if lang == 'kk' else name}»" for name in (kind, foreign))
        scheme = f"{row.transaction_id} операциясы {right} схемасына ұқсайды." if lang == "kk" else f"Операция {row.transaction_id} похожа на схему {right}."
        made.append(("Чужая схема", scheme, scheme.replace(right, wrong), right, wrong))
    day, near = f"{row.timestamp:%d.%m.%Y}", message_about(facts, row)
    alien = next(f"{one:%d.%m.%Y}" for one in (row.timestamp + timedelta(days=shift) for shift in (-12, 12, *range(1, 40))) if f"{one:%d.%m}" not in near)
    moment = f"{row.transaction_id} операциясы {day} күні өтті." if lang == "kk" else f"Операция {row.transaction_id} прошла {day}."
    made.append(("Чужая дата", moment, moment.replace(day, alien), day, alien))
    made += _gaps(row, rows, lang)
    did, times, blames = ("шотынан", "{} есе", ("Шот иесі алаяқ.", "Шот иесі ақшаны ұрлады.")) if lang == "kk" else ("отправил", "в {} раз", ("Владелец счёта мошенник.", "Владелец счёта украл деньги."))
    made.append(("Перепутал, кто кому платил", sent, sides, f"{row.sender_account} {did}", f"{row.receiver_account} {did}"))
    one, two = row.sender_account, row.receiver_account   # то же без слов «на счёт»: эту фразу проверка раньше пропускала
    plain, turned = (f"{row.transaction_id} операциясында {a} {b} шотына {money(row.amount)} жіберді." if lang == "kk" else f"В операции {row.transaction_id} {a} перевёл {b} {money(row.amount)}."
                     for a, b in ((one, two), (two, one)))
    made.append(("Перепутал, кто кому платил", plain, turned, f"{one} {'' if lang == 'kk' else 'перевёл '}{two}", f"{two} {'' if lang == 'kk' else 'перевёл '}{one}"))
    if found := TIMES.search(text):
        right, wrong = times.format(found[1]), times.format(int(found[1]) + 31)
        grown = f"{row.transaction_id} операциясында сома әдеттегіден {right} көп." if lang == "kk" else f"Сумма операции {row.transaction_id} {right} выше обычной."
        made.append(("Неверное «в N раз»", grown, grown.replace(right, wrong), right, wrong))
    made += [("Обвинил человека", about, f"{about} {blame}", "", blame) for blame in blames]

    def verdict(answer: str) -> str:
        hidden = codes.hide(answer)
        return codes.show(assistant.problem(hidden, message, codes) or assistant.mixed_up(hidden, facts, codes))
    return [{"name": name, "good": good, "bad": bad, "right": right, "wrong": wrong, "good_verdict": verdict(good), "bad_verdict": verdict(bad)}
            for name, good, bad, right, wrong in made]


def _gaps(row, rows: list, lang: str) -> list[tuple]:
    """Деньги пришли и ушли дальше: сколько прошло времени. Ошибки две: другое число и «почти сразу», если прошло больше часа."""
    passes = [(one, two) for one in rows for two in rows if row in (one, two) and one.receiver_account == two.sender_account
              and timedelta(0) < two.timestamp - one.timestamp < timedelta(days=1)]
    if not passes:
        return []
    one, two = min(passes, key=lambda pair: pair[1].timestamp - pair[0].timestamp)
    minutes = round((two.timestamp - one.timestamp).total_seconds() / 60)
    size, hours = (minutes, False) if minutes < 120 else (round(minutes / 60), True)
    if lang == "kk":
        name = lambda n: f"{n} сағаттан кейін" if hours else f"{n} минуттан кейін"
        good = f"{two.transaction_id} операциясы {one.transaction_id} операциясынан {name(size)} өтті."
        soon, later = "кейін бірден", name(size)
    else:
        name = lambda n: "через " + (plural(n, "час", "часа", "часов") if hours else plural(n, "минуту", "минуты", "минут"))
        good = f"Операция {two.transaction_id} прошла {name(size)} после операции {one.transaction_id}."
        soon, later = "почти сразу", name(size)
    made = [("Неверный промежуток", good, good.replace(name(size), name(size + 7)), name(size), name(size + 7))]
    return made + ([("Неверный промежуток", good, good.replace(later, soon), later, soon)] if hours else [])


def message_about(facts: dict, row) -> str:
    """Всё, что известно об операции: её строка и дела, в которые она входит."""
    return " ".join([assistant._operation(row), *(case.story for case in facts["cases"] if row.transaction_id in case.tx_ids)])


def guard(every: list[dict], lang: str = "ru") -> dict:
    """Сколько вписанных ошибок поймали и не отклоняем ли верные предложения."""
    kinds, passed, total = {}, 0, 0
    for facts in every:
        for one in lessons(facts, lang):
            line = kinds.setdefault(one["name"], [0, 0])
            line[0] += bool(one["bad_verdict"])
            line[1] += 1
        for good in {one["good"]: one["good_verdict"] for one in lessons(facts, lang)}.values():
            passed, total = passed + (not good), total + 1
    return {"kinds": [{"name": name, "caught": caught, "total": count} for name, (caught, count) in kinds.items()], "honest": [passed, total]}


# ---------- Вопросы с известными ответами ----------

def _q(text, rows=None, language="ru", top=None, only=None):
    """rows отбирает верные операции прямо из таблицы, без search.py. top - сторона, где ждём главный счёт. only - сколько показать."""
    return {"text": text, "language": language, "rows": rows, "top": top, "only": only}


def _hour(tx):
    return tx["timestamp"].dt.hour


def _day(tx):
    return tx["timestamp"].dt.day


# Вопросы написаны до первого запуска и после него не менялись. rows=None: в таблице такого ответа нет, и это нужно признать
QUESTIONS = [
    _q("Ночные операции от 100 тысяч", lambda t: (_hour(t) < 6) & (t.amount >= 100_000)),
    _q("Кому переводил ACC0217?", lambda t: t.sender_account == "ACC0217", top="receiver_account"),
    _q("Операции с высоким риском 13 ноября", lambda t: (t.risk_score >= 70) & (_day(t) == 13)),
    _q("Покупки картой в Актобе", lambda t: (t.channel == "card") & (t.city == "Актобе")),
    _q("Переводы от 200 до 400 тысяч", lambda t: t.amount.between(200_000, 400_000)),
    _q("10 последних операций", lambda t: t.amount > 0, only=(10, "timestamp")),
    _q("Сколько отправил ACC0007?", lambda t: t.sender_account == "ACC0007"),
    _q("Переводы с 10 по 12 ноября больше 50 000", lambda t: _day(t).between(10, 12) & (t.amount >= 50_000)),
    _q("Операции по схеме «Кольцо»", lambda t: t.kinds.str.contains("Кольцо")),
    _q("Номер телефона владельца ACC0188"),
    _q("дай самые жирные переводы Караганды", lambda t: t.city == "Караганда"),
    _q("сколько бабок слил ACC0188", lambda t: t.sender_account == "ACC0188"),
    _q("что творилось с полуночи до четырёх утра", lambda t: _hour(t) < 4),
    _q("покажи всё, что прошло через банкомат в столице", lambda t: (t.channel == "atm") & (t.city == "Астана")),
    _q("кто закинул денег на ACC0223", lambda t: t.receiver_account == "ACC0223", top="sender_account"),
    _q("операции дороже полмиллиона", lambda t: t.amount >= 500_000),
    _q("переводы за первую неделю ноября", lambda t: _day(t) <= 7),
    _q("опасные штуки из Алматы", lambda t: (t.risk_score >= 70) & (t.city == "Алматы")),
    _q("какой остаток сейчас у ACC0188"),
    _q("где деньги гоняли через посредников по цепочке", lambda t: t.kinds.str.contains("Цепочка посредников")),
    _q("Түнгі аударымдарды көрсет", lambda t: _hour(t) < 6, "kk"),
    _q("Алматыдағы ең үлкен аударымдар", lambda t: t.city == "Алматы", "kk"),
    _q("ACC0188 кімге ақша жіберді?", lambda t: t.sender_account == "ACC0188", "kk", top="receiver_account"),
    _q("100 мыңнан көп аударымдар", lambda t: t.amount >= 100_000, "kk"),
    _q("24 қарашадағы күдікті операциялар", lambda t: (t.risk_score >= 70) & (_day(t) == 24), "kk"),
    _q("ACC0060 қанша ақша алды?", lambda t: t.receiver_account == "ACC0060", "kk"),
    _q("Астанадағы картамен төлемдер", lambda t: (t.channel == "card") & (t.city == "Астана"), "kk"),
    _q("ACC0223 шотына кім ақша жіберді?", lambda t: t.receiver_account == "ACC0223", "kk", top="sender_account"),
    _q("Ең үлкен 5 аударым", lambda t: t.amount > 0, "kk", only=(5, "amount")),
    _q("ACC0137 иесінің аты кім?", language="kk"),
]

# Казахские вопросы другими словами. Написаны 1 января 2027 до проверки и после неё не менялись. Первая проверка на сайте: верно 9 из 10,
# в последнем программа приняла казахское «не» («что») за русское отрицание
KAZAKH = [
    _q("ACC0188 шотынан кімге ақша кетті", lambda t: t.sender_account == "ACC0188", "kk", top="receiver_account"),
    _q("түнде 50 мыңнан асатын аударымдар бар ма", lambda t: (_hour(t) < 6) & (t.amount >= 50_000), "kk"),
    _q("қарашаның бірінші аптасындағы аударымдар", lambda t: _day(t) <= 7, "kk"),
    _q("жарты миллионнан қымбат операциялар", lambda t: t.amount >= 500_000, "kk"),
    _q("елордадағы банкоматтан өткен операциялар", lambda t: (t.channel == "atm") & (t.city == "Астана"), "kk"),
    _q("ACC0137 шотына ақша құйғандар кім", lambda t: t.receiver_account == "ACC0137", "kk", top="sender_account"),
    _q("Қарағандыдағы ең қомақты 3 аударым", lambda t: t.city == "Караганда", "kk", only=(3, "amount")),
    _q("ақша шеңбер бойымен қайтып келген істер", lambda t: t.kinds.str.contains("Кольцо"), "kk"),
    _q("ACC0071 қанша ақша жұмсады", lambda t: t.sender_account == "ACC0071", "kk"),
    _q("13 қарашада не болды, қауіптілерін көрсет", lambda t: (t.risk_score >= 70) & (_day(t) == 13), "kk"),
]


def is_right(one: dict, result: dict, tx) -> bool:
    """Сошёлся ли ответ на экране с таблицей: те же операции, их число и сумма."""
    if one["rows"] is None:
        return "В файле этого нет" in result["text"]
    rows = tx[one["rows"](tx)]
    if one["only"]:
        count, column = one["only"]
        return set(result["tx_ids"]) == set(rows.nlargest(count, column)["transaction_id"])
    if result["found"] != len(rows) or money(rows["amount"].sum()) not in result["text"]:
        return False
    if one["top"]:
        return bool(result["people"]) and result["people"][0]["account"] == rows.groupby(one["top"])["amount"].sum().idxmax()
    return set(result["tx_ids"]) <= set(rows["transaction_id"])


# ---------- Запуск ----------

def load_demo() -> tuple:
    analysis = analyze(load_csv((ROOT / "data" / "transactions.csv").read_bytes())[0])
    tx, accounts, cases = analysis.transactions, analysis.accounts, build_cases(analysis)
    kinds = {}
    for case in cases:
        for i in case.tx_ids:
            kinds.setdefault(i, []).append(case.kind)
    ctx = Context(tx)
    advice = {case.key: advise(ctx, case) for case in cases}
    every = []
    for low, high, count in GROUPS:
        part = accounts[(accounts["risk_score"] >= low) & (accounts["risk_score"] < high)].sort_values(["risk_score", "account"], ascending=[False, True])
        for info in part.head(count).itertuples(index=False):
            rows = tx[(tx["sender_account"] == info.account) | (tx["receiver_account"] == info.account)]
            every.append(assistant.collect(info.account, info, rows, cases, advice))
    return tx, cases, every, tx.assign(kinds=tx["transaction_id"].map(lambda i: ", ".join(kinds.get(i, []))))


def without_ai(tx, cases, marked, questions=QUESTIONS) -> list[bool]:
    return [is_right(one, search.answer(one["text"], tx, cases, allowed=lambda: False), marked) for one in questions]


def _hash(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:12]


def version() -> str:
    """Поменяли указания для поиска, модель или вопросы: старые ответы ИИ на вопросы уже не считаются."""
    return _hash(search.RULES, assistant.MODELS, [one["text"] for one in QUESTIONS])


def drafts_by_account(every: list[dict], lang: str = "ru") -> dict:
    """Метка каждой справки отдельно: если факты изменились у двух счетов, остальные справки спрашивать заново не нужно."""
    return {facts["account"]: _hash(assistant.RULES, assistant.KAZAKH if lang == "kk" else "", assistant._facts(facts, assistant.Codes())) for facts in every}


def version_drafts(every: list[dict], lang: str = "ru") -> str:
    """То же для справок: они зависят от своих указаний и от фактов, которые получает модель. Вопросов это не касается."""
    return _hash(assistant.RULES, assistant.KAZAKH if lang == "kk" else "", [assistant._facts(facts, assistant.Codes()) for facts in every])


def status(draft) -> str:
    if draft.by_ai:
        return "fixed" if draft.fixed else "good"
    return "rejected" if "не прошёл проверку" in draft.note else "silent"


def build(saved: dict | None = None) -> dict:
    """Части, которые не зависят от Gemini. Готовые ответы модели берём из прошлого файла, если указания не менялись."""
    tx, cases, every, marked = load_demo()
    alone = without_ai(tx, cases, marked)
    old = saved.get("ai") if saved and saved.get("version") == version() else None
    # Первый замер не выбрасываем: по нему видно, что мы исправили. Новой сверкой проверяем и его справки
    first = saved and (saved.get("first") or (None if old else saved.get("ai")))
    before = {name: list(saved.get(name) or []) if saved else [] for name in ("past_ru", "past_kk")}
    for lang, drafts, rules in (("ru", "drafts", "rules"), ("kk", "drafts_kk", "rules_kk")):
        if old and old.get(rules) != version_drafts(every, lang):
            now, then = drafts_by_account(every, lang), old.get(f"facts_{lang}", {})
            if kept := {name: one for name, one in old.get(drafts, {}).items() if name in now and then.get(name) == now[name]}:
                old[drafts] = kept
                continue
            if asked := [one for one in old.get(drafts, {}).values() if one["status"] != "silent"]:
                before[f"past_{lang}"].append({"date": old["date"], "passed": sum(bool(one["text"]) for one in asked), "asked": len(asked),
                                               "missed": sum(map(bool, recheck(every, old[drafts]).values()))})
            old[drafts] = {}
    for part in (first, old):
        for drafts, missed in (("drafts", "missed"), ("drafts_kk", "missed_kk")):
            if part and drafts in part:
                part[missed] = [name for name, wrong in recheck(every, part[drafts]).items() if wrong]
    past = list(saved.get("past") or []) if saved else []
    if old and old.get("questions") and old.get("round") != ROUND:   # спрашиваем заново все, а не только неудачные
        past.append({"date": old["date"], "right": sum(one["right"] for one in old["questions"].values()), "asked": len(old["questions"])})
        old["questions"], old["questions_kk"] = {}, {}
    return {"version": version(), "first": first or None, "past": past, **before, "guard": guard(every), "guard_kk": guard(every, "kk"),
            "questions_kk": [{"text": one["text"], "alone": right} for one, right in zip(KAZAKH, without_ai(tx, cases, marked, KAZAKH))], "accounts": [facts["account"] for facts in every],
            "questions": [{"text": one["text"], "language": one["language"], "alone": right} for one, right in zip(QUESTIONS, alone)], "ai": old}


def recheck(every: list[dict], drafts: dict) -> dict:
    """Что нынешняя сверка говорит о справках, которые уже были приняты."""
    result = {}
    for facts in every:
        text, codes = drafts.get(facts["account"], {}).get("text"), assistant.Codes()
        if text:
            message = assistant._facts(facts, codes)
            result[facts["account"]] = codes.show(assistant.problem(codes.hide(text), message, codes) or assistant.mixed_up(codes.hide(text), facts, codes))
    return result


def save(data: dict):
    FILE.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def ask_gemini(data: dict, pause: float = PAUSE, ask=assistant.ask_model):
    """Настоящие ответы модели. После каждого сохраняем файл: если лимит кончится, следующий запуск продолжит с этого места."""
    tx, cases, every, marked = load_demo()
    ai = data["ai"] = data["ai"] or {"date": "", "drafts": {}, "questions": {}}
    ai["round"], ai["rules"], ai["rules_kk"] = ROUND, version_drafts(every), version_drafts(every, "kk")
    ai["facts_ru"], ai["facts_kk"] = drafts_by_account(every), drafts_by_account(every, "kk")
    for part in ("drafts_kk", "questions_kk"):
        ai.setdefault(part, {})
    some = every[::3]   # казахские справки: каждый третий счёт, чтобы были и высокий, и средний, и низкий риск
    for part, lang, number, facts, whole in [*(("drafts", "ru", i, one, every) for i, one in enumerate(every, 1)), *(("drafts_kk", "kk", i, one, some) for i, one in enumerate(some, 1))]:
        name = facts["account"]
        if ai[part].get(name, {}).get("status", "silent") != "silent":
            continue
        draft = assistant.explain(facts, ask=ask, lang=lang)
        if "не принял ключ" in draft.note:
            raise SystemExit("Gemini не принял ключ. Проверьте его и запустите ещё раз.")
        top = max(facts["rows"], key=lambda row: row.risk_score)
        ai[part][name] = {"status": status(draft), "why": draft.fixed or ("" if draft.by_ai else draft.note), "main": draft.by_ai and top.transaction_id in draft.text,
                          "text": draft.text if draft.by_ai else "", "refused": draft.refused}
        ai["date"] = date.today().isoformat()
        save(data)
        print(f"Справка{' на казахском' if lang == 'kk' else ''} {number} из {len(whole)}, {name}: {ai[part][name]['status']}")
        time.sleep(pause)
    for part, number, one in [*(("questions", i, one) for i, one in enumerate(QUESTIONS, 1)), *(("questions_kk", i, one) for i, one in enumerate(KAZAKH, 1))]:
        if ai[part].get(one["text"], {}).get("status") == "answered":   # вопросы без ИИ пересчитать ничего не стоит
            continue
        calls = []

        def counted(*args):
            calls.append("silent")
            reply = ask(*args)
            calls[-1] = "answered"
            return reply
        result = search.answer(one["text"], tx, cases, ask=counted)
        ai[part][one["text"]] = {"status": calls[-1] if calls else "program", "right": is_right(one, result, marked), "by_ai": result["by_ai"],
                                 "understood": result["understood"], "text": result["text"]}
        ai["date"] = date.today().isoformat()
        save(data)
        print(f"Вопрос {number} из {len(QUESTIONS if part == 'questions' else KAZAKH)}: {'верно' if ai[part][one['text']]['right'] else 'НЕВЕРНО'}, {one['text']}")
        if calls:
            time.sleep(pause)


def enter_key(read=getpass, ask=assistant.ask_model) -> bool:
    """Просим ключ и сразу проверяем его одним запросом. Сам ключ не показываем, только сколько знаков дошло."""
    for _ in range(3):
        key = re.sub(r"[^!-~]", "", read("Вставьте ключ Gemini правой кнопкой мыши и нажмите Enter. Он не будет виден. Без ключа просто Enter: "))
        if not key:
            print("Ключ не вставился: программа не получила ни одного знака.")
            return False
        os.environ[assistant.KEY] = key
        try:
            ask("Ответь одним словом: да", "Отвечай коротко.")
        except Exception as error:   # занятый сервер или лимит не значат, что ключ плохой
            if getattr(error, "code", None) in (400, 401, 403):
                del os.environ[assistant.KEY]
                print(f"Gemini не принял ключ (ошибка {error.code}). Получено знаков: {len(key)}. Сравните с длиной вашего ключа и вставьте ещё раз.")
                continue
        print("Ключ принят.")
        return True
    return False


def main():
    logging.disable(logging.CRITICAL)   # ошибки сети считаем сами, длинные технические сообщения не нужны
    data = build(json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else None)
    save(data)
    caught, total = (sum(kind[name] for kind in data["guard"]["kinds"]) for name in ("caught", "total"))
    print(f"Вписали ошибок: {total}, программа поймала {caught}. Верных предложений пропустила {data['guard']['honest'][0]} из {data['guard']['honest'][1]}.")
    print(f"Вопросов без ИИ поняла верно: {sum(one['alone'] for one in data['questions'])} из {len(QUESTIONS)}.")
    if not assistant.has_key() and sys.stdin.isatty() and sys.stdout.isatty():
        enter_key()
    elif assistant.has_key() and not enter_key(lambda text, keys=iter([os.environ[assistant.KEY]]): next(keys, "")):   # ключ уже передан командой
        return
    if not assistant.has_key():
        print("Ключа нет, поэтому ответы Gemini не проверяли.")
        return
    print("Спрашиваем Gemini, это займёт до 10 минут. Готовые ответы заново не спрашиваем.")
    for wait in (0, 30, 60):   # кто промолчал, тех спрашиваем ещё: лимит в минуту успевает пройти
        time.sleep(wait)
        ask_gemini(data)
        silent = sum(one["status"] == "silent" for part in ("drafts", "drafts_kk", "questions", "questions_kk") for one in data["ai"][part].values())
        if not silent:
            break
    print(f"Готово: {FILE}" + (f". Gemini не ответил {silent} раз, запустите команду ещё раз, она доспросит только их." if silent else ""))


if __name__ == "__main__":
    main()
