"""ИИ-ассистент: короткая справка по счёту, всегда черновик для аналитика.

Модели передаём только посчитанные признаки. Номера счетов и операций заменяем кодами [С1], [О1],
а настоящие подставляем обратно уже у себя. Ответ проверяем: если в нём есть код или сумма, которых не было
в признаках, или обвинение, показываем справку по правилам. Без ключа или интернета справка тоже по правилам.
"""
import logging
import os
import re
from dataclasses import dataclass

import pandas as pd

from .cases import Case
from .rules import money, plural
from .scoring import NO_SIGNS, level

MODEL = "claude-opus-5-6"
TIMEOUT = 40          # секунд: дольше аналитик ждать не будет
MAX_OPERATIONS = 8
MAX_CASES = 5
ACCUSING = re.compile(r"винов|мошенник|преступник|заблокир|заморо[зж]|арест", re.IGNORECASE)
CODE = re.compile(r"\[[СО]\d+\]")
AMOUNT = re.compile(r"\d{1,3}(?:\s\d{3})+(?!\d)|\d+")

RULES = """Ты помогаешь аналитику банка. По готовым признакам напиши короткую справку о счёте на русском языке.

Ответь тремя короткими абзацами без заголовков и разметки:
1. Что произошло: суммы, время и порядок событий.
2. Почему риск такой: объясни признаки простыми словами.
3. Что проверить человеку и какое честное объяснение возможно.

Правила:
- Используй только факты из сообщения. Ничего не додумывай и не считай новых сумм.
- Ссылайся на операции и счета их кодами точно как в тексте, например [О1] и [С1].
- Никого не обвиняй и не предлагай ограничивать счёт. Решение принимает аналитик.
- Не больше 120 слов."""


@dataclass
class Draft:
    text: str
    by_ai: bool
    note: str   # почему справка не от ИИ, пусто если от ИИ


class Codes:
    """Замена настоящих номеров кодами и обратно."""

    def __init__(self):
        self.code, self.real = {}, {}

    def add(self, letter: str, name: str) -> str:
        if (letter, name) not in self.code:
            number = sum(kind == letter for kind, _ in self.code) + 1
            code = f"[{letter}{number}]"
            self.code[letter, name], self.real[code] = code, name
        return self.code[letter, name]

    def hide(self, text: str) -> str:
        names = {name: code for (_, name), code in self.code.items()}
        if not names:
            return text
        longest = sorted(names, key=len, reverse=True)
        found = re.compile(r"(?<!\w)(" + "|".join(map(re.escape, longest)) + r")(?!\w)")
        return found.sub(lambda match: names[match.group(1)], text)

    def show(self, text: str) -> str:
        return CODE.sub(lambda match: self.real[match.group()], text)


def collect(account: str, info, rows: pd.DataFrame, cases: list[Case]) -> dict:
    """Факты о счёте, которые уже посчитаны: оценка, причины, главные операции и дела."""
    top = rows.sort_values(["risk_score", "amount"], ascending=False).head(MAX_OPERATIONS).sort_values("timestamp")
    return {"account": account, "info": info, "rows": list(top.itertuples(index=False)),
            "cases": [case for case in cases if account in case.accounts][:MAX_CASES]}


def _describe(row) -> str:
    return (f"{row.transaction_id}, {row.timestamp:%d.%m.%Y %H:%M}: {row.sender_account} отправил {money(row.amount)} "
            f"на {row.receiver_account}, риск {row.risk_score}")


def _facts(facts: dict, codes: Codes) -> str:
    """Сообщение для модели, где вместо номеров стоят коды."""
    info = facts["info"]
    codes.add("С", facts["account"])
    for row in facts["rows"]:
        codes.add("О", row.transaction_id)
        codes.add("С", row.sender_account)
        codes.add("С", row.receiver_account)
    for case in facts["cases"]:
        for name in case.accounts:
            codes.add("С", name)
    lines = [f"Счёт {facts['account']}: риск {info.risk_score} из 100, уровень {level(info.risk_score)}.",
             f"Отправил {info.sent_count} раз, всего {money(info.sent_sum)}. "
             f"Получил {info.received_count} раз, всего {money(info.received_sum)}.",
             "Причины оценки:", *[f"- {reason}" for reason in info.reasons],
             "Главные операции:", *[f"- {_describe(row)}. Причина: {row.reasons[0]}" for row in facts["rows"]]]
    if facts["cases"]:
        lines += ["Дела с этим счётом:", *[f"- {case.kind}: {case.story}" for case in facts["cases"]]]
    return codes.hide("\n".join(lines))


def by_rules(facts: dict) -> str:
    """Справка без ИИ: те же факты, собранные в три абзаца."""
    info, rows, cases = facts["info"], facts["rows"], facts["cases"]
    risky = [row for row in rows if row.risk_score >= 70]
    if cases:
        happened = " ".join(case.story for case in cases[:2])
    else:
        happened = (f"{facts['account']} отправил деньги {plural(info.sent_count, 'раз', 'раза', 'раз')} "
                    f"и получил {plural(info.received_count, 'раз', 'раза', 'раз')}.")
    if risky:
        happened += " Операции с высоким риском: " + ", ".join(row.transaction_id for row in risky) + "."
    if info.reasons == [NO_SIGNS]:
        why = f"Риск {info.risk_score} из 100, {level(info.risk_score)}. Явных признаков риска у счёта не найдено."
    else:
        why = f"Риск {info.risk_score} из 100, {level(info.risk_score)}. Причины: " + "; ".join(info.reasons) + "."
    if risky or info.risk_score >= 40:
        check = ("Проверьте назначение переводов и спросите владельца, он ли их делал. Возможно честное объяснение: "
                 "крупная покупка, помощь родным или общий сбор денег. Решение принимает аналитик.")
    else:
        check = "Отдельная проверка не обязательна. Если счёт встретился в другом деле, посмотрите его связи на графе."
    return f"{happened}\n\n{why}\n\n{check}"


def _numbers(text: str) -> set[str]:
    return {re.sub(r"\s", "", found) for found in AMOUNT.findall(CODE.sub(" ", text))}


def problem(answer: str, facts: str, codes: Codes) -> str:
    """Что не так с ответом модели. Пустая строка - ответ можно показать."""
    used = set(CODE.findall(answer))
    if not answer.strip():
        return "ответ пустой"
    if used - set(codes.real):
        return "ответ ссылается на операцию или счёт, которых нет в данных"
    if not any(code.startswith("[О") for code in used) and any(code.startswith("[О") for code in codes.real):
        return "в ответе нет ссылок на операции"
    if {n for n in _numbers(answer) if len(n) >= 3} - _numbers(facts):
        return "в ответе есть число, которого нет в данных"
    if ACCUSING.search(answer):
        return "ответ похож на обвинение"
    return ""


def _ask_model(text: str) -> str:
    import anthropic  # только здесь: без ключа библиотека не нужна

    client = anthropic.Anthropic(timeout=TIMEOUT, max_retries=0)
    response = client.beta.messages.create(
        model=MODEL, max_tokens=4000, system=RULES, output_config={"effort": "low"},
        betas=["server-side-fallback-2026-07-01"], fallbacks="default",
        messages=[{"role": "user", "content": text}])
    if response.stop_reason != "end_turn":
        raise ValueError(f"модель остановилась: {response.stop_reason}")
    return "".join(block.text for block in response.content if block.type == "text").strip()


def explain(facts: dict, ask=_ask_model) -> Draft:
    draft = by_rules(facts)
    if not os.environ.get("ANTHROPIC_API_KEY"):
        return Draft(draft, False, "Ключ ИИ не подключён, поэтому справку собрали правила сайта.")
    codes = Codes()
    text = _facts(facts, codes)
    try:
        answer = ask(text)
    except Exception:  # нет сети, лимит, неверный ключ: аналитик всё равно получает справку
        logging.exception("ИИ-ассистент не ответил")
        return Draft(draft, False, "ИИ сейчас не отвечает, поэтому справку собрали правила сайта.")
    wrong = problem(answer, text, codes)
    if wrong:
        return Draft(draft, False, f"Ответ ИИ не прошёл проверку ({wrong}), поэтому справку собрали правила сайта.")
    return Draft(codes.show(answer), True, "")
