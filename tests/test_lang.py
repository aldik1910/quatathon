"""Казахская версия: у каждой фразы сайта есть перевод, числа в нём стоят на своих местах."""
import ast
import json
import re
from pathlib import Path

import pytest

import app as app_module
from trace_lite import assistant, duel
from trace_lite.advice import advice_lines
from trace_lite.lang import DICTIONARY, kazakh, known

ROOT = Path(__file__).parent.parent
PAIRS = [line.split(" => ", 1) for line in DICTIONARY.read_text(encoding="utf-8").splitlines() if " => " in line and not line.startswith("#")]
PLACE = re.compile(r"\{n?\}")
# Слова, которые человек не видит: названия колонок, ключи и части регулярных выражений
HIDDEN = {"Қазақша", "Русский", "Операция-", "Карта:", "Схема", "Нашли", "Подбросили", "все", "Одиночный транзит", "Медленная цепочка", "кошелек", "счет", "ТЕНГЕ", "валюта",
          "время", "дата", "крипто-", "а", "ов", "ом", "кошельком", "к началу:",
          "~покупатель", "~получатель", "~знакомый", "~близкий", "операция", "ответ", "подозрительно", "риск", "да", "нет", "высокий", "низкий", "средний", "обычный", "В файле только номера"}
PYTHON = ("rules", "cases", "advice", "proof", "loader", "crypto", "report", "groups", "graph", "duel", "scoring", "answers", "compare", "second", "questions", "excel", "style")


def test_places_match():
    assert len(PAIRS) > 800 and len({text for text, _ in PAIRS}) == len(PAIRS)
    for text, ours in PAIRS:
        places = {int(number) for number in re.findall(r"\{(\d)\}", ours)}
        assert places == set(range(len(PLACE.findall(text)))), text


def pieces_of_python(path: Path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip = {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}
    for call in ast.walk(tree):   # регулярные выражения и вывод в консоль
        if isinstance(call, ast.Call) and ast.unparse(call.func) in ("re.sub", "re.compile", "print"):
            skip |= {id(node) for node in ast.walk(call)}
    return [node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip]


def pieces_of_page(path: Path):
    """Строки из кода страницы без комментариев. Вставки ${...} разбираем как отдельный код."""
    code, found, i, stack = path.read_text(encoding="utf-8"), [], 0, []
    text = None   # собираем строку в обратных кавычках
    while i < len(code):
        if text is not None:
            if code[i] == "`":
                found.append(text)
                text, i = None, i + 1
            elif code.startswith("${", i):
                found.append(text)
                stack.append(0)
                text, i = None, i + 2
            else:
                text, i = text + code[i], i + 1
            continue
        if code.startswith("//", i) and code[i - 1] != ":":
            i = code.find("\n", i)
        elif code.startswith("/*", i):
            i = code.find("*/", i) + 2
        elif literal := re.compile(r'"((?:[^"\\\n]|\\.)*)"').match(code, i):
            found.append(literal[1])
            i = literal.end()
        elif code[i] == "`":
            text, i = "", i + 1
        else:
            if stack and code[i] == "{":
                stack[-1] += 1
            elif stack and code[i] == "}":
                if stack[-1] == 0:
                    stack.pop()
                    text = ""
                else:
                    stack[-1] -= 1
            i += 1
    return found


@pytest.mark.parametrize("path", [*(ROOT / "trace_lite" / f"{name}.py" for name in PYTHON),
                                  *(ROOT / "web" / f"{name}.js" for name in ("app", "hints", "live", "tour", "story", "motion", "duel", "hall", "graph", "city"))], ids=lambda path: path.name)
def test_every_phrase_is_translated(path):
    """Новую русскую фразу нужно добавить в web/kk.txt, иначе в казахской версии она останется русской."""
    left = "\n".join(text for text, _ in PAIRS).lower()
    pieces = pieces_of_python(path) if path.suffix == ".py" else pieces_of_page(path)
    missing = []
    for piece in pieces:
        for part in re.split(r"\{\w*\}", piece.replace("\\u00a0", " ").replace("\u00a0", " ")):
            for one in re.split(r"(?<=[.!?]) (?=[А-ЯЁA-Z0-9«])", part):   # переводчик тоже делит текст на предложения
                one = one.strip(" \n;,.:()%+«»")
                if re.search("[а-яё]", one, re.IGNORECASE) and one not in HIDDEN and one.lower() not in left:
                    missing.append(one)
    assert not missing


def phrases(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (dict, list, tuple)):
        for one in value.values() if isinstance(value, dict) else value:
            yield from phrases(one)


def test_case_file_has_no_russian_left():
    work = app_module.demo()
    texts = {reason for reasons in [*work.tx["reasons"], *work.accounts["reasons"]] for reason in reasons} | {case.story for case in work.cases}
    for case in work.cases:
        advice = work.case_advice(case)
        texts |= {advice["ask"], advice["signal"]["text"], *advice["bad"], *advice["good"], *advice_lines(advice)}
    texts |= set(phrases(json.loads((ROOT / "data" / "proof.json").read_text(encoding="utf-8"))))
    texts |= {words for one in work.second for words in one["words"]} | set(phrases([one["what"] and one["name"] for one in json.loads((ROOT / "data" / "outside.json").read_text(encoding="utf-8"))["sets"]]))
    assert not [text for text in texts if not known(text)]


def test_numbers_and_names_stay():
    assert kazakh("ACC0071 отправил 250\u00a0000\u00a0₸, и за 5 ч к нему вернулось 245\u00a0000\u00a0₸. По пути деньги прошли через 2 счёта.") == (
        "ACC0071 шотынан 250\u00a0000\u00a0₸ жіберілді, 5 сағ ішінде 245\u00a0000\u00a0₸ осы шотқа қайтып келді. Жолда ақша 2 шоттан өтті.")
    assert kazakh("Счёт Иван") == "Иван шоты" and kazakh("Мой файл.csv") == "Мой файл.csv"


def test_report_titles():
    titles = {f"{case.kind}: {case.accounts[0]}" for case in app_module.demo().cases}
    assert all(known(title) for title in titles)
    assert kazakh("Разделили и собрали: ACC0217") == "Бөліп, қайта жинау: ACC0217"


def test_reports_in_kazakh():
    client, headers = app_module.app.test_client(), {"X-Lang": "kk"}
    case = app_module.demo().cases[0]
    for answer in (client.post("/api/report", json={"case": case.key, "outcome": "Подозрительно", "note": "моя заметка"}, headers=headers),
                   client.post("/api/summary.pdf", json={}, headers=headers)):
        assert answer.status_code == 200 and answer.data.startswith(b"%PDF")


def test_ai_draft_in_kazakh(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    work = app_module.demo()
    info = work.accounts.set_index("account", drop=False).loc["ACC0071"]
    facts = assistant.collect("ACC0071", info, work.account_rows("ACC0071"), work.cases)
    asked = []

    def model(reply):
        def call(text, rules, until=None):
            asked.append(rules)
            return reply
        return call
    good = "[О1] операциясында ақша жіберілген. Тәуекелдің себебі түсінікті. Шот иесіне қоңырау шалып, төлемнің мақсатын сұраңыз."
    for reply, by_ai in ((good, True), ("В операции [О1] отправлены деньги.", False), ("[О1]: шот иесі кінәлі және алаяқ.", False)):
        monkeypatch.setattr(assistant, "ask_model", model(reply))
        assert assistant.explain(facts, ask=assistant.ask_model, lang="kk").by_ai is by_ai
    assert all("қазақ тілінде" in rules and "на русском языке" not in rules for rules in asked)


def test_duel_reasons_have_no_russian_left():
    """Причин из «Дуэли» может не быть в демо-файле, поэтому проверяем их отдельно."""
    arena, texts = app_module.demo().arena, set()
    for plan, people in duel.PEOPLE.items():
        for amount in (50000, 100000, 300000, 900000, 3000000):
            for pause in (2, 30, 360, 1440, 2880):
                for fee in (0, 20):
                    texts |= {reason for move in duel.play(arena, plan, amount, (people[0] + people[1]) // 2, pause, fee)["moves"] for reason in move["reasons"]}
    assert len(texts) > 50 and not [text for text in texts if not known(text)]
