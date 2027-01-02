"""Короткие числа и слова о счёте в ответе ИИ: возраст, проценты, количество, «нет других операций».

Длинные суммы сверяет assistant.py. Здесь то, что раньше проходило: «счёту 26 дней», хотя 26 дней другому счёту,
и «у всех участников нет других операций», хотя у первого отправителя их много.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import re

from .gaps import WORDS, without_minutes

ACCOUNT = re.compile(r"\[С\d+\]")
LIST = re.compile(r"\[С\d+\](?:(?:\s*,\s*|\s+(?:и|мен|және|а также)\s+)\[С\d+\])*")
# «Счёту 26 дней», «открыт 7–8 дней назад», «19 күн бұрын ашылған». «Через 5 дней» и «менее 30 дней» это не возраст
AGE = re.compile(r"(?<![\d.:–-])(?<!\bза )(?<!через )(?<!спустя )(?<!менее )(?<!меньше )(?<!моложе )(?<!младше )(?<!более )(?<!больше )(?<!старше )(?<!чем )(?<!последние )"
                 r"(\d{1,5})(?:\s*[-–—]\s*(\d{1,5}))?[\s-]*(?:дн(?:я|ей|\b)|день\b|күн(?!і|дер))(?!\s+(?:ішінде|кейін))", re.IGNORECASE)
ABOUT_AGE = re.compile(r"сч[её]т|открыт|существу|возраст|\bшот|ашыл|жасы", re.IGNORECASE)
PERCENT = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|процент|пайыз)")
# «Нет других операций», «не имеют иных операций», «пустые счета», «басқа операциялары жоқ»
_OTHER = r"(?:друг|ин)(?:их|ой|ых)\s+(?:операц|перевод|транзакц|истори|движен|активност)\w*\b"
EMPTY = re.compile(rf"(?:\bнет|\bбез|\bне\s+(?:име\w+|соверша\w+|был\w*|дела\w+|найдено|видно)|\bотсутств\w+)(?:\s+(?!кроме|котор)[\w-]+){{0,3}}?\s+{_OTHER}(?!\s+(?:в этот|за этот|в тот))"
                   rf"|\b{_OTHER}(?!\s+(?:в этот|за этот|в тот|по счёту в этот))[^.;,]{{0,60}}?\s(?:нет\b|не\s+(?:было|найдено|видно|соверша\w+|име\w+)|отсутств\w+)"
                   r"|\bпуст(?:ые|ых|ыми|ой|ым|ы)\b|\bбасқа\s+(?:операция|аударым)\w*\s+(?:\w+\s+){0,2}?жоқ|\bбос\s+шот", re.IGNORECASE)
# Все вместе с первым отправителем. «Все получатели» и «все посредники» это другое
EVERYONE = re.compile(r"\b(?:вс[ея]х?|барлық)\s+(?:(?P<count>\w+)\s+)?(?:эти\s+|этих\s+)?(?:участник|счета|счетов|сч[её]та-участник|звень|қатысушы|шот)\w*|\bни у кого из участник|\bникто из участник|\bни (?:у )?од\w+ (?:из )?(?:участник|сч[её]т)", re.IGNORECASE)
NOT_FIRST = re.compile(r"получател|посредник|промежуточн|алушы|делдал|большинств|кроме|остальн", re.IGNORECASE)
# О нескольких счетах сразу: «ряд счетов, которые выглядят пустыми» не про тот счёт, что назван раньше
SEVERAL = re.compile(r"\bсчета\b|\bсчетов\b|\bсчетам|\bполучател(?:и|ей|ям)|\bпосредник(?:и|ов|ам)|\bучастник(?:и|ов|ам)|\b(?:у )?них\b|шоттар|алушылар|делдалдар", re.IGNORECASE)
MANY = re.compile(r"пуст(?:ые|ых|ыми|ы)\b|име(?:ют|ли)|соверша(?:ли|ют)|дела(?:ли|ют)", re.IGNORECASE)
ONE_ACCOUNT = re.compile(r"\bсч[её]т(?:а|у|е)?\b|\bвладел\w+", re.IGNORECASE)
DATES = re.compile(r"\b24/7\b|\d{4}-\d{2}-\d{2}|\d{1,2}[./]\d{2}(?:[./]\d{2,4})?|\d{1,2}:\d{2}|\b\d{4}\b(?=\s*(?:год|г\.|жыл))")
DAY_AND_MONTH = re.compile(r"(?:\d{1,2}\s*(?:[-–—]|по|до|и|мен)\s*)?\d{1,2}(?=\s+(?:январ|феврал|март|апрел|ма[йя]\b|июн|июл|август|сентябр|октябр|ноябр|декабр|қаңтар|ақпан|наурыз|сәуір|мамыр|маусым|шілде|тамыз|қыркүйек|қазан|қараша|желтоқсан))", re.IGNORECASE)
COUNT = re.compile(r"(?<![\d.,:№#])\d{1,2}(?![\d%]|[.,:]\d|\s\d{3}\b)")

# Дни это не количество переводов: возраст сверяет wrong_age, а сроки в днях не сверяем
DAYS = re.compile(r"(?:\d{1,5}\s*[-–—]\s*)?\d{1,5}[\s-]*(?:дн|день|күн)\w*", re.IGNORECASE)


def wrong_age(sentence: str, ages: dict, owner: str) -> bool:
    """Возраст чужого счёта. ages - самый маленький и самый большой возраст за файл, None - возраста в файле нет."""
    if not ABOUT_AGE.search(sentence):
        return False
    for found in AGE.finditer(sentence):
        before = ACCOUNT.findall(sentence[:found.start()])
        after = re.match(r"\s*(?:\w+\s+){0,2}?сч[её]т\w*\s+(\[С\d+\])", sentence[found.end():])
        whose = before[-1] if before else after[1] if after else owner
        if whose not in ages:
            continue
        low, high = ages[whose] or (None, None)
        if low is None or not any(low <= int(one) <= high for one in found.groups() if one):
            return True
    return False


def wrong_empty(sentence: str, cases: list[dict], owner: str) -> bool:
    """Пустым назван счёт, у которого есть другие операции. cases - дела: first, busy (у кого есть другие операции) и empty."""
    busy = {code for case in cases for code in case["busy"]} - {code for case in cases for code in case["empty"]}
    for found in EMPTY.finditer(sentence):
        every = EVERYONE.search(sentence)
        if every and not NOT_FIRST.search(sentence):
            count = every["count"] or ""
            number = int(count) if count.isdigit() else WORDS.get(count.lower(), 0)
            if cases and not any(not case["busy"] or number and number == len(case["empty"]) for case in cases):
                return True
        lists = [one for one in LIST.finditer(sentence) if one.end() <= found.start()]
        after = re.match(r"[^.;,\[]{0,25}", sentence[found.end():]).end() + found.end()
        named = ACCOUNT.findall(lists[-1][0]) if lists else ACCOUNT.findall(m[0]) if (m := LIST.match(sentence, after)) else []
        if len(named) == 1 and (MANY.search(found[0]) or lists and SEVERAL.search(sentence[lists[-1].end():found.start()])):
            named = []
        elif not named and not every and not MANY.search(found[0]) and not NOT_FIRST.search(sentence) and ONE_ACCOUNT.search(sentence):
            named = [owner]
        if busy & set(named):
            return True
    return False


def wrong_percent(answer: str, facts: str, amounts: list[float]) -> bool:
    """Процент должен быть в фактах или получаться из двух сумм: сколько из полученного отправили дальше."""
    known = {float(one.replace(",", ".")) for one in PERCENT.findall(facts)}
    known |= {100.0} | {one / two * 100 for one in amounts for two in amounts if 0 < one <= two}
    return any(min(abs(float(one.replace(",", ".")) - real) for real in known) > 1 for one in PERCENT.findall(answer))


def _counts(text: str) -> set[int]:
    for pattern in (re.compile(r"\[[СО]\d+\]"), DATES, DAY_AND_MONTH, PERCENT, DAYS):
        text = pattern.sub(" ", text)
    return {int(one) for one in COUNT.findall(text)}


def wrong_count(answer: str, facts: str, more: set[int]) -> bool:
    """Количество переводов, людей и «риск 94 из 100»: такое число должно встретиться в фактах. more - то, что модель может сосчитать сама."""
    return bool(_counts(without_minutes(answer)) - _counts(facts) - more)
