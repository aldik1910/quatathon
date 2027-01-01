"""Промежутки времени в ответе ИИ: «через 54 минуты», «за 4 ч», «почти сразу», «бір сағат ішінде».

Сверяем со временем операций. «Почти сразу» и «в течение часа» верны, только если между поступлением и отправкой не больше часа.
"""
from __future__ import annotations  # чтобы запись «str | None» понимал и Python 3.9
import re

SOON = 61   # минут: столько ещё называем «сразу» и «в течение часа», правило транзита тоже берёт час
WORDS = {word: i for i, words in enumerate(("один одного одну одна бір", "два две двух екі", "три трёх трех үш", "четыре четырёх четырех төрт", "пять пяти бес",
                                            "шесть шести алты", "семь семи жеті", "восемь восьми сегіз", "девять девяти тоғыз", "десять десяти он"), 1) for word in words.split()}
_N = r"(\d+|" + "|".join(sorted(WORDS, key=len, reverse=True)) + r")"
_HOURS, _MINUTES = r"\s*-?(?:ч\b\.?|час(?:а|ов|ам)?\b|сағат\w*)", r"\s*-?(?:мин(?:ут\w*)?\b\.?)"
# «В 3 часа ночи» и «с 18 до 24 часов» это время на часах, а не промежуток
GAP = re.compile(r"(?<![\d.:])(?<!\bв )(?<!\bдо )(?<!\bс )\b(?:" + _N + _HOURS + r"(?:\s+(?:и\s+)?" + _N + _MINUTES + r")?|" + _N + _MINUTES + r")", re.IGNORECASE)
HALF = re.compile(r"\bполчаса\b|\bжарты сағат", re.IGNORECASE)
AN_HOUR = re.compile(r"\b(?:через|спустя)\s+час\b", re.IGNORECASE)
WITHIN = re.compile(r"\b(?:в течение|в пределах|(?<!более чем )(?<!больше чем )за|менее(?:,? чем)?(?: за| через)?|меньше(?:,? чем)?(?: за| через)?)\s+(?:(?:1|один|одного|одну)\s+)?(?:час(?:а)?|полчаса)\b"
                    r"|\b(?:бір|1)\s+сағат(?:тан аз|қа жетпе\w*|\s+ішінде)|\bсағат ішінде", re.IGNORECASE)
# «Сразу нескольким» и «сразу от пяти человек» это не про время
AT_ONCE = re.compile(r"\bпочти\s+сразу\b|\bсразу\s+(?:же|после|затем|дальше|далее)\b|\bсразу\b(?!\s+(?:несколь|всем|всех|все\b|дв|тр|пят|от\b|на\b|по\b|с\b|в\b|из\b|из-за|\d))"
                     r"|\bтут же\b|\bмоментально\b|\bмгновенно\b|\bнемедленно\b|\bнезамедлительно\b|\bбірден\b(?!\s+(?:бірнеше|\d|екі|үш|бес))|\bдереу\b|\bлезде\b|\bіле-шала", re.IGNORECASE)
GAVE = r"(?:отправ|перев[её]|перечисл|перес[лы]|жібер|аудар)"
ACCOUNT = re.compile(r"\[С\d+\]")
AFTER = re.compile(r"\b(?:через|спустя|позже|кейін|соң)\b", re.IGNORECASE)
SOON_KNOWN = re.compile(r"в течение часа|почти вс[её]", re.IGNORECASE)


def without_minutes(text: str) -> str:
    """«116 минут» в фактах так не записано: это число сверяет wrong_gap, а не общий список чисел."""
    return GAP.sub(" ", text)


def _number(text: str) -> int:
    return int(text) if text.isdigit() else WORDS[text.lower()]


def said(text: str) -> list[tuple[int, bool]]:
    """Названные промежутки: минуты и точность. True значит, что названы минуты, False - только целые часы."""
    found = [(_number(hours) * 60 + (_number(rest) if rest else 0), bool(rest)) if hours else (_number(minutes), True) for hours, rest, minutes in GAP.findall(WITHIN.sub(" ", text))]
    return found + [(30, False)] * len(HALF.findall(WITHIN.sub(" ", text))) + [(60, False)] * len(AN_HOUR.findall(text))


def _fits(one: tuple[int, bool], real: float) -> bool:
    minutes, exact = one
    return abs(real - minutes) <= 1 if exact else abs(real - minutes) < (10 if minutes == 30 else 60)


def _between(one, two) -> float:
    return abs((two.timestamp - one.timestamp).total_seconds()) / 60


def wrong_gap(sentence: str, rows: dict, meant: list[str], side, about: str, message: str) -> bool:
    """Есть ли в предложении промежуток, которого нет в данных.

    rows - главные операции по кодам, meant - о каких из них предложение, side - код счёта по номеру, about - факты об этих операциях словами, message - все факты счёта.
    """
    gaps, soon = said(sentence), bool(WITHIN.search(sentence) or AT_ONCE.search(sentence))
    if not gaps and not soon:
        return False
    # Операцию могли назвать и без номера: «ACC0144 перевёл деньги ACC0066»
    accounts = set(ACCOUNT.findall(sentence))
    meant = list(dict.fromkeys(meant)) or [code for code, row in rows.items() if {side(row.sender_account), side(row.receiver_account)} <= accounts]
    chosen = [rows[code] for code in meant]
    # «[О2] прошла через 54 минуты после [О1]»: сверяем именно эти две. Иначе вторая операция может быть из соседнего предложения
    two_only = len(chosen) == 2 and AFTER.search(sentence)
    others = chosen if two_only else list(rows.values())
    real = [_between(one, two) for one in chosen or others for two in others if one is not two] + [minutes for minutes, _ in said(about if two_only else message)]
    if any(not any(_fits(one, gap) for gap in real) for one in gaps):
        return True
    return soon and not _soon(sentence, rows, chosen, side, about)


def _soon(sentence: str, rows: dict, chosen: list, side, about: str) -> bool:
    """Правда ли, что деньги ушли в течение часа."""
    every = list(rows.values())
    # «[С3] почти сразу отправил деньги дальше»: сама отправка может быть чужой, о ней говорит причина операции
    for found in re.finditer(r"(\[С\d+\])((?:[^.;\[]|\[О\d+\])*)", sentence):
        if (WITHIN.search(found[2]) or AT_ONCE.search(found[2])) and re.search(GAVE, found[2], re.IGNORECASE):
            if any(side(row.receiver_account) == found[1] and "Получатель отправил почти всю сумму дальше в течение часа" in row.reasons for row in every):
                return True
    if any("Отправитель получил деньги и в течение часа почти все отправил дальше" in row.reasons for row in chosen):
        return True
    passes = [(one, two) for one in chosen for two in chosen if one.receiver_account == two.sender_account and one.timestamp < two.timestamp]
    if not passes and len(chosen) == 1:
        one = chosen[0]
        passes = [(one, two) for two in every if one.receiver_account == two.sender_account and one.timestamp < two.timestamp] + \
                 [(two, one) for two in every if two.receiver_account == one.sender_account and two.timestamp < one.timestamp]
    if passes:
        return any(_between(*pair) <= SOON for pair in passes)
    # Отдельных переводов не видно. Верим, если о быстрой отправке или серии за час говорят сами факты
    return bool(SOON_KNOWN.search(about)) or any(minutes <= SOON for minutes, _ in said(about)) or any(_between(one, two) <= SOON for one in chosen for two in chosen if one is not two)
