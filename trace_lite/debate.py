"""Спорное дело: ИИ отвечает дважды, сначала за проверку, потом за клиента.

Нужен, только когда аналитик сомневается: дело похоже на обычный перевод или клиент не смог его объяснить.
Оба ответа проходят ту же сверку с файлом, что и справка (assistant.py). Что делать дальше, решают не ответы ИИ, а правила (advice.py, answers.py).
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import json
import logging
import re
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from .assistant import (KAZAKH, ONLY_KAZAKH, PATIENCE, REFUSALS, RETRY_BEFORE, SENTENCE, Codes, Draft, _codes, _facts, _right, ask_model, compared, has_key,
                        mixed_up, problem)

FILE = Path(__file__).parent.parent / "data" / "debate.json"   # ответы к примеру, полученные заранее: на показе не ждём и не зависим от сети
# Догадки о человеке: в файле только переводы, поэтому помощник «за проверку» о таком писать не может
GUESS = re.compile(r"давлени|указк|указани|инструкци|третьи\w+ лиц|подозрева|подделать|довер|обман|скрыва|скрыт|қысым|үшінші тұлға|нұсқау|жасыр", re.IGNORECASE)
NOT_SCHEME = re.compile(r"схем\w* повтор|повтор\w* схем|необычн\w+ сумм\w+[»\"]? (?:это )?схем|схем\w* [«\"]?необычн|әдеттен тыс сома[»\"]?(?: деп аталатын| атты| деген)? схема|схемаға жат", re.IGNORECASE)
# А объяснение за клиента всегда догадка, пока его не подтвердили документом
EXPLAINS = re.compile(r"покуп|оплат|долг|подар|помощ|помог|родств|поездк|услуг|сделк|сатып ал|қарыз|сыйлық|көмек|туыс|төлем", re.IGNORECASE)
MAYBE = re.compile(r"возможн|может|могл|если|подтверд|документ|чек|договор|мүмкін|раста|құжат|шарт", re.IGNORECASE)
RUSSIAN = re.compile(r"возможно|получател|отправител|перевод|документ[ао]", re.IGNORECASE)   # слова из указания, которые ИИ иногда забывает перевести
LONGEST = 900   # знаков. Длиннее аналитик читать не станет

COMMON = """

Правила:
- Пиши одним абзацем без заголовков и разметки, не больше 70 слов, простыми словами.
- Используй только факты из сообщения. Ничего не додумывай и не считай новых сумм и процентов.
- Хотя бы одну операцию назови её кодом точно как в тексте, например [О1]. Счета тоже называй кодами, например [С1].
- Не путай стороны перевода. В строке «[С1] отправил 1 000 ₸ на [С2]» отправитель [С1], а получатель [С2].
- Сумму и слова «в N раз выше» пиши рядом с кодом той операции, к которой они относятся. Обычная сумма относится к отправителю.
- «Получатель новый» значит, что отправитель раньше ему не платил. Отправителя новым не называй.
- Схемой называй только дело из раздела «Дела с этим счётом». «Необычная сумма» это признак, а не схема.
- Никого не обвиняй и не предлагай ограничивать счёт. Слов «мошенник», «виновен», «преступник», «украл» и «заблокировать» быть не должно. Решение принимает аналитик."""
AGAINST = """Аналитик банка сомневается в деле. Ты отвечаешь за проверку. Напиши на русском языке два или три коротких предложения: какие факты в этом деле настораживают сильнее всего и какой документ попросить. Начни с самого сильного факта.
Пиши только о том, что видно в переводах. О чувствах, намерениях и честности клиента, о давлении на него и о чужих указаниях не пиши: этого в файле нет.
Факты в пользу клиента не обсуждай: о них скажет другой помощник.""" + COMMON
FOR = """Аналитик банка сомневается в деле. Ты отвечаешь за клиента. Возьми то, что в сообщении настораживает, и напиши на русском языке, как это можно объяснить честно.
Сначала назови факты в пользу клиента, если они есть в сообщении. Потом одно или два возможных объяснения. Каждое предложение с объяснением начинай словом «Возможно»: это догадка, а не факт. В конце скажи, какой документ это подтвердит.""" + COMMON


def by_facts(advice: dict, reasons: list[str]) -> tuple[str, str]:
    """Обе стороны без ИИ: факты, которые уже посчитали правила."""
    return " ".join(advice["bad"]) or "; ".join(reasons), " ".join(advice["good"]) or "В файле таких фактов не нашлось."


def message(facts: dict, codes: Codes) -> str:
    """Что видит ИИ. Итоги и период всего файла убираем: по ним он писал «счёту почти месяц», хотя это срок выгрузки, а не возраст счёта."""
    text = _facts(facts, codes)
    lines = [line for line in text.split("\n") if not line.startswith(("Отправил ", "Все переводы счёта"))]
    receivers = {row.receiver_account for row in facts["rows"]}
    if len(receivers) == 1:   # «получатель не переслал дальше»: называем, кто это, иначе ИИ припишет это отправителю
        only = codes.code["С", receivers.pop()]
        lines = [line.replace("получатель не переслал", f"получатель {only} не переслал") for line in lines]
    return "\n".join(lines)


def wrong(answer: str, text: str, facts: dict, codes: Codes, lang: str, client: bool) -> str:
    """Что не так с ответом. Пустая строка значит, что ответ можно показать."""
    if lang == "kk" and len(ONLY_KAZAKH.findall(answer)) < len(answer) / 20:
        return "ответ не на казахском"
    if lang == "kk" and RUSSIAN.search(answer):
        return "в казахском ответе русские слова"
    if len(answer) > LONGEST:
        return "ответ слишком длинный"
    if NOT_SCHEME.search(answer):
        return "схемой названо то, что схемой не является"
    if not client and GUESS.search(answer):
        return "в ответе догадка о человеке, а не факт из файла"
    if client and any(EXPLAINS.search(one) and not MAYBE.search(one) for one in SENTENCE.split(answer)):
        return "догадка названа фактом, перед объяснением нужно слово «возможно»"
    return problem(answer, text, codes) or mixed_up(answer, facts, codes)


def _side(rules: str, facts: dict, spare: str, lang: str, ask) -> Draft:
    started, codes, client = time.monotonic(), Codes(), rules is FOR
    text = message(facts, codes)
    if lang == "kk":
        rules = rules.replace(" на русском языке", "").replace("«Возможно»", "«Мүмкін»") + KAZAKH
    try:
        answer = _codes(ask(text, rules, until=started + PATIENCE)).strip()
        bad = wrong(answer, text, facts, codes, lang, client)
        if bad and time.monotonic() - started < RETRY_BEFORE:
            answer = _codes(ask(f"{text}\n\nПрошлый ответ отклонён: {bad}.{_right(bad, facts, codes)} Напиши заново без этой ошибки.", rules, until=started + PATIENCE)).strip()
            bad = wrong(answer, text, facts, codes, lang, client)
    except Exception as error:  # аналитик всё равно видит факты
        logging.exception("Спор: ИИ не ответил")
        return Draft(spare, False, f"{REFUSALS.get(getattr(error, 'code', None), 'ИИ сейчас не отвечает')}, поэтому здесь факты, которые нашли правила.")
    if bad:
        return Draft(spare, False, f"Ответ ИИ не прошёл проверку ({codes.show(bad)}), поэтому здесь факты, которые нашли правила.")
    return Draft(codes.show(answer), True, "", compared(answer))


def debate(facts: dict, advice: dict, reasons: list[str], lang: str = "ru", allowed: bool = True, ask=ask_model) -> tuple[Draft, Draft]:
    """(за проверку, за клиента). Спрашиваем сразу обоих: каждый видит одни и те же факты, а аналитик ждёт один раз."""
    spare = by_facts(advice, reasons)
    if not has_key() or not allowed:
        note = "Слишком много запросов к ИИ подряд, поэтому здесь факты, которые нашли правила." if has_key() else "Ключ ИИ не подключён, поэтому здесь факты, которые нашли правила."
        return Draft(spare[0], False, note), Draft(spare[1], False, note)
    with ThreadPoolExecutor(2) as both:
        first, second = [both.submit(_side, rules, facts, text, lang, ask) for rules, text in zip((AGAINST, FOR), spare)]
        return first.result(), second.result()


def prepared(file: str) -> dict:
    """Готовые ответы к делам примера: {язык: {дело: [за проверку, за клиента]}}. К другому файлу их не показываем."""
    saved = json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}
    return saved.get("answers", {}) if saved.get("file") == file else {}
