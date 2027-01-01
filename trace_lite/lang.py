"""Казахская версия для текстов, которые собирает сервер: отчёты PDF. Страницу переводит web/lang.js по тому же словарю.

Расчёты и названия внутри программы остаются русскими, меняется только готовая фраза перед печатью.
"""
import re
from functools import lru_cache
from pathlib import Path

DICTIONARY = Path(__file__).parent.parent / "web" / "kk.txt"
CITY_IN_KAZAKH = {"Караганда": "қарағанды", "Актобе": "ақтөбе", "Уральск": "орал"}   # где название отличается
RUSSIAN = re.compile(r"[а-яё]", re.IGNORECASE)
NEW_SENTENCE = re.compile(r"[.!?] (?=[А-ЯЁ])")
SLOT = re.compile(r"(\{n?\}|\([^()|]+(?:\|[^()|]+)+\))")
SPLITS = ((re.compile(r"(?<=[.!?]) (?=[А-ЯЁA-Z0-9«])"), " "), (re.compile("; "), "; "), (re.compile(" → "), " → "), (re.compile(", "), ", "), (re.compile(": "), ": "))


def _rule(part: str) -> str:
    if part == "{}":
        return "(.+?)"
    if part == "{n}":
        return r"(\d[\d\s.,–]*)"
    if SLOT.fullmatch(part):
        return "(?:" + "|".join(map(re.escape, part[1:-1].split("|"))) + ")"
    return re.escape(part).replace(r"\ ", " ").replace(" ", "[ \u00a0]")   # перед ₸ стоит неразрывный пробел


@lru_cache(maxsize=1)
def dictionary() -> tuple:
    """Готовые фразы и фразы с местами для чисел и имён, сначала самые длинные."""
    exact, patterns = {}, []
    for line in DICTIONARY.read_text(encoding="utf-8").splitlines():
        if line.startswith("#") or " => " not in line:
            continue
        text, ours = line.split(" => ", 1)
        ours = ours.replace(" ₸", "\u00a0₸")
        if "{}" in text or "{n}" in text:
            patterns.append((len(re.sub(r"\{n?\}", "", text)), re.compile("".join(map(_rule, SLOT.split(text)))), ours, (text.startswith("{}. "), text.endswith(": {}"))))
        else:
            exact[text] = ours
    return exact, sorted(patterns, key=lambda one: -one[0])


def _by_pattern(text: str, strict: bool, depth: int):
    for _, rule, ours, (first, last) in dictionary()[1]:
        found = rule.fullmatch(text)
        if not found:
            continue
        # Несколько предложений подряд бывают только перед добавкой «{}. Других операций нет» и после слов «Что спросить: {}»
        inside = [None if NEW_SENTENCE.search(part) and not (first and i == 0 or last and i == rule.groups - 1) else _find(part, strict, depth + 1) for i, part in enumerate(found.groups())]
        if None not in inside:
            return re.sub(r"\{(\d)\}", lambda place: inside[int(place[1])], ours)
    return None


def _find(text: str, strict: bool, depth: int = 0):
    """strict: всё внутри фразы тоже должно перевестись, иначе None."""
    if not RUSSIAN.search(text):
        return text
    exact, plain = dictionary()[0], text.replace("\u00a0", " ")
    if plain in exact:
        return exact[plain]
    if depth > 6:
        return None if strict else text
    whole = _by_pattern(text, True, depth)
    if whole is not None:
        return whole
    for split, join in SPLITS:
        parts = split.split(text)
        if len(parts) > 1:
            ours = [_find(part, True, depth + 1) for part in parts]
            if None not in ours:
                return join.join(ours)
    if text.endswith("."):   # причина оценки внутри рассказа стоит с точкой
        ours = _find(text[:-1], True, depth + 1)
        if ours is not None:
            return ours + "."
    if strict:
        return None
    loose = _by_pattern(text, False, depth)
    return text if loose is None else loose


@lru_cache(maxsize=4000)
def kazakh(text: str) -> str:
    """Перевод фразы. Чего нет в словаре, остаётся как было: это может быть имя из чужого файла."""
    return _find(text.strip(), False)


def known(text: str) -> bool:
    return _find(text.strip(), True) is not None
